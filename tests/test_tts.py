"""Tests for the TTS platform."""

from __future__ import annotations

import base64
import json
from types import MappingProxyType
from typing import Any

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import chat_session
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant.common import MockConfigEntry

from custom_components.myjarvis_webhook_conversation.const import (
    CONF_AUTH_TYPE,
    CONF_PASSWORD,
    CONF_TIMEOUT,
    CONF_USERNAME,
    CONF_VOICE,
    CONF_VOICES,
    CONF_WEBHOOK_URL,
    DOMAIN,
    AuthType,
)
from custom_components.myjarvis_webhook_conversation.tts import (
    ATTR_WHISPER,
    WebhookConversationTextToSpeechEntity,
)
from custom_components.myjarvis_webhook_conversation.whisper_state import (
    WhisperStateStore,
)

from .conftest import (
    TTS_WEBHOOK_URL,
    make_subentry,
    setup_entry,
    tts_subentry_data,
)


def _make_subentry(data: dict[str, Any]) -> ConfigSubentry:
    return ConfigSubentry(
        data=MappingProxyType(data),
        subentry_type="tts",
        title="Test TTS",
        unique_id=None,
    )


def _make_entity(data: dict[str, Any]) -> WebhookConversationTextToSpeechEntity:
    entry = MockConfigEntry(domain=DOMAIN, version=2, data={})
    return WebhookConversationTextToSpeechEntity(entry, _make_subentry(data))


@pytest.fixture
async def tts_entity(hass: HomeAssistant) -> WebhookConversationTextToSpeechEntity:
    """Set up an entry with a TTS subentry and return its entity."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[make_subentry("tts", tts_subentry_data(), title="Test TTS")],
    )
    await setup_entry(hass, entry)

    subentry_id = next(iter(entry.subentries))
    from homeassistant.helpers import entity_registry as er

    entity_id = er.async_get(hass).async_get_entity_id("tts", DOMAIN, subentry_id)
    assert entity_id is not None
    component = hass.data["tts"]
    entity = component.get_entity(entity_id)
    assert isinstance(entity, WebhookConversationTextToSpeechEntity)
    return entity


def _sent_payload(aioclient_mock: Any) -> dict[str, Any]:
    method, url, data, headers = aioclient_mock.mock_calls[-1]
    return json.loads(data) if isinstance(data, (str, bytes, bytearray)) else data


async def test_payload_and_wav_response(
    hass: HomeAssistant,
    aioclient_mock: Any,
    tts_entity: WebhookConversationTextToSpeechEntity,
) -> None:
    """Payload contains text, language, voice_id and default whisper=False."""
    aioclient_mock.post(
        TTS_WEBHOOK_URL,
        content=b"RIFFfake-wav",
        headers={"Content-Type": "audio/wav"},
    )

    audio_format, audio_bytes = await tts_entity.async_get_tts_audio(
        "Hallo Welt", "de-DE", options={}
    )

    assert audio_format == "wav"
    assert audio_bytes == b"RIFFfake-wav"
    payload = _sent_payload(aioclient_mock)
    assert payload == {
        "text": "Hallo Welt",
        "language": "de-DE",
        "voice_id": "voice-1",
        "whisper": False,
    }


async def test_mp3_response(
    hass: HomeAssistant,
    aioclient_mock: Any,
    tts_entity: WebhookConversationTextToSpeechEntity,
) -> None:
    """mp3 responses are accepted."""
    aioclient_mock.post(
        TTS_WEBHOOK_URL,
        content=b"ID3fake-mp3",
        headers={"Content-Type": "audio/mp3"},
    )

    audio_format, audio_bytes = await tts_entity.async_get_tts_audio(
        "Hallo", "de-DE", options={}
    )

    assert audio_format == "mp3"
    assert audio_bytes == b"ID3fake-mp3"


@pytest.mark.parametrize(
    ("content_type", "reason"),
    [
        ("audio/ogg", "unsupported format"),
        ("text/plain", "unsupported format"),
        ("audio/wav; charset=utf-8", "content-type parameters"),
        (None, "missing content type"),
        ("audio", "missing slash"),
    ],
    ids=["ogg", "text", "params", "missing", "no-slash"],
)
async def test_invalid_content_type(
    hass: HomeAssistant,
    aioclient_mock: Any,
    tts_entity: WebhookConversationTextToSpeechEntity,
    content_type: str | None,
    reason: str,
) -> None:
    """Non wav/mp3 Content-Types are rejected."""
    headers = {"Content-Type": content_type} if content_type else {}
    aioclient_mock.post(TTS_WEBHOOK_URL, content=b"x", headers=headers)

    with pytest.raises(HomeAssistantError):
        await tts_entity.async_get_tts_audio("Hallo", "de-DE", options={})


async def test_http_error_raises(
    hass: HomeAssistant,
    aioclient_mock: Any,
    tts_entity: WebhookConversationTextToSpeechEntity,
) -> None:
    """Non-200 responses raise HomeAssistantError."""
    resp = aioclient_mock.request("post", TTS_WEBHOOK_URL, status=500, text="boom")
    resp.reason = "Internal Server Error"

    with pytest.raises(HomeAssistantError, match="HTTP 500"):
        await tts_entity.async_get_tts_audio("Hallo", "de-DE", options={})


async def test_explicit_whisper_option_wins(
    hass: HomeAssistant,
    aioclient_mock: Any,
    tts_entity: WebhookConversationTextToSpeechEntity,
) -> None:
    """An explicit whisper option always wins over the store."""
    aioclient_mock.post(
        TTS_WEBHOOK_URL, content=b"x", headers={"Content-Type": "audio/wav"}
    )
    store = WhisperStateStore()
    store.record("conv-1", True)
    hass.data.setdefault(DOMAIN, {})["whisper_state"] = store

    with chat_session.async_get_chat_session(hass, "conv-1", context=None):
        await tts_entity.async_get_tts_audio(
            "Hallo", "de-DE", options={ATTR_WHISPER: False}
        )

    assert _sent_payload(aioclient_mock)["whisper"] is False
    # Store entry must remain untouched when the explicit option wins
    assert store.consume("conv-1") is True


@pytest.mark.parametrize(
    "whisper_value", ["false", "true", 0, 1, None], ids=["str-false", "str-true", "zero", "one", "none"]
)
async def test_whisper_option_is_strict_bool(
    hass: HomeAssistant,
    aioclient_mock: Any,
    tts_entity: WebhookConversationTextToSpeechEntity,
    whisper_value: Any,
) -> None:
    """Only real booleans enable whisper (fail-closed)."""
    aioclient_mock.post(
        TTS_WEBHOOK_URL, content=b"x", headers={"Content-Type": "audio/wav"}
    )

    await tts_entity.async_get_tts_audio(
        "Hallo", "de-DE", options={ATTR_WHISPER: whisper_value}
    )

    assert _sent_payload(aioclient_mock)["whisper"] is False


async def test_explicit_whisper_true(
    hass: HomeAssistant,
    aioclient_mock: Any,
    tts_entity: WebhookConversationTextToSpeechEntity,
) -> None:
    """Explicit whisper=True enables whisper."""
    aioclient_mock.post(
        TTS_WEBHOOK_URL, content=b"x", headers={"Content-Type": "audio/wav"}
    )

    await tts_entity.async_get_tts_audio(
        "Hallo", "de-DE", options={ATTR_WHISPER: True}
    )

    assert _sent_payload(aioclient_mock)["whisper"] is True


async def test_whisper_from_session_store_is_consumed_once(
    hass: HomeAssistant,
    aioclient_mock: Any,
    tts_entity: WebhookConversationTextToSpeechEntity,
) -> None:
    """Without explicit option, the store value is consumed exactly once."""
    aioclient_mock.post(
        TTS_WEBHOOK_URL, content=b"x", headers={"Content-Type": "audio/wav"}
    )
    store = WhisperStateStore()
    store.record("conv-1", True)
    hass.data.setdefault(DOMAIN, {})["whisper_state"] = store

    with chat_session.async_get_chat_session(hass, "conv-1", context=None):
        await tts_entity.async_get_tts_audio("Hallo", "de-DE", options={})
        first = _sent_payload(aioclient_mock)["whisper"]

        await tts_entity.async_get_tts_audio("Hallo", "de-DE", options={})
        second = _sent_payload(aioclient_mock)["whisper"]

    assert first is True
    assert second is False


async def test_whisper_fails_closed_without_session(
    hass: HomeAssistant,
    aioclient_mock: Any,
    tts_entity: WebhookConversationTextToSpeechEntity,
) -> None:
    """Missing session context or store yields whisper=False."""
    aioclient_mock.post(
        TTS_WEBHOOK_URL, content=b"x", headers={"Content-Type": "audio/wav"}
    )

    await tts_entity.async_get_tts_audio("Hallo", "de-DE", options={})

    assert _sent_payload(aioclient_mock)["whisper"] is False


async def test_whisper_fails_closed_without_store(
    hass: HomeAssistant,
    aioclient_mock: Any,
    tts_entity: WebhookConversationTextToSpeechEntity,
) -> None:
    """An active session without a whisper store yields whisper=False."""
    aioclient_mock.post(
        TTS_WEBHOOK_URL, content=b"x", headers={"Content-Type": "audio/wav"}
    )

    with chat_session.async_get_chat_session(hass, "conv-no-store", context=None):
        await tts_entity.async_get_tts_audio("Hallo", "de-DE", options={})

    assert _sent_payload(aioclient_mock)["whisper"] is False


async def test_default_options_is_side_effect_free(
    hass: HomeAssistant,
    tts_entity: WebhookConversationTextToSpeechEntity,
) -> None:
    """Reading default_options does not consume the store."""
    store = WhisperStateStore()
    store.record("conv-1", True)
    hass.data.setdefault(DOMAIN, {})["whisper_state"] = store

    with chat_session.async_get_chat_session(hass, "conv-1", context=None):
        options = tts_entity.default_options
        assert options["voice"] == tts_entity.async_get_supported_voices("de-DE")[0]

    assert store.consume("conv-1") is True


async def test_basic_auth_header(
    hass: HomeAssistant,
    aioclient_mock: Any,
) -> None:
    """Basic auth credentials are sent as Authorization header."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "tts",
                tts_subentry_data(
                    **{
                        CONF_AUTH_TYPE: AuthType.BASIC,
                        CONF_USERNAME: "user",
                        CONF_PASSWORD: "pass",
                    }
                ),
                title="Test TTS",
            )
        ],
    )
    await setup_entry(hass, entry)
    from homeassistant.helpers import entity_registry as er

    subentry_id = next(iter(entry.subentries))
    entity_id = er.async_get(hass).async_get_entity_id("tts", DOMAIN, subentry_id)
    entity = hass.data["tts"].get_entity(entity_id)
    aioclient_mock.post(
        TTS_WEBHOOK_URL, content=b"x", headers={"Content-Type": "audio/wav"}
    )

    await entity.async_get_tts_audio("Hallo", "de-DE", options={})

    _, _, _, headers = aioclient_mock.mock_calls[-1]
    expected = base64.b64encode(b"user:pass").decode()
    assert headers["Authorization"] == f"Basic {expected}"


async def test_incomplete_basic_auth_sends_no_header(
    hass: HomeAssistant,
    aioclient_mock: Any,
) -> None:
    """Basic auth with missing password sends no Authorization header."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "tts",
                tts_subentry_data(
                    **{CONF_AUTH_TYPE: AuthType.BASIC, CONF_USERNAME: "user"}
                ),
                title="Test TTS",
            )
        ],
    )
    await setup_entry(hass, entry)
    from homeassistant.helpers import entity_registry as er

    subentry_id = next(iter(entry.subentries))
    entity_id = er.async_get(hass).async_get_entity_id("tts", DOMAIN, subentry_id)
    entity = hass.data["tts"].get_entity(entity_id)
    aioclient_mock.post(
        TTS_WEBHOOK_URL, content=b"x", headers={"Content-Type": "audio/wav"}
    )

    await entity.async_get_tts_audio("Hallo", "de-DE", options={})

    _, _, _, headers = aioclient_mock.mock_calls[-1]
    assert "Authorization" not in headers


async def test_timeout_comes_from_subentry(
    hass: HomeAssistant,
    aioclient_mock: Any,
) -> None:
    """The timeout configured in the TTS subentry is used (regression)."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "tts", tts_subentry_data(**{CONF_TIMEOUT: 42}), title="Test TTS"
            )
        ],
    )
    await setup_entry(hass, entry)
    from homeassistant.helpers import entity_registry as er

    subentry_id = next(iter(entry.subentries))
    entity_id = er.async_get(hass).async_get_entity_id("tts", DOMAIN, subentry_id)
    entity = hass.data["tts"].get_entity(entity_id)
    aioclient_mock.post(
        TTS_WEBHOOK_URL, content=b"x", headers={"Content-Type": "audio/wav"}
    )

    session = async_get_clientsession(hass)
    original_request = session._request
    seen: dict[str, Any] = {}

    async def _capture(*args: Any, **kwargs: Any) -> Any:
        seen.update(kwargs)
        return await original_request(*args, **kwargs)

    session._request = _capture 
    await entity.async_get_tts_audio("Hallo", "de-DE", options={})

    assert seen["timeout"].total == 42


def test_constructor_requires_voice_id() -> None:
    """Missing voice_id fails at construction (fail-closed)."""
    with pytest.raises(HomeAssistantError, match="voice_id"):
        _make_entity({CONF_WEBHOOK_URL: TTS_WEBHOOK_URL})


def test_constructor_legacy_voices_fallback() -> None:
    """Legacy voices list falls back to its first entry."""
    entity = _make_entity(
        {CONF_WEBHOOK_URL: TTS_WEBHOOK_URL, CONF_VOICES: ["legacy-voice"]}
    )
    voices = entity.async_get_supported_voices("de-DE")
    assert voices is not None
    assert voices[0].voice_id == "legacy-voice"


def test_constructor_defaults_and_supported_options() -> None:
    """Voices, languages and supported options are set up correctly."""
    entity = _make_entity({CONF_WEBHOOK_URL: TTS_WEBHOOK_URL, CONF_VOICE: "v1"})
    assert entity.supported_languages == ["de-DE"]
    assert entity.default_language == "de-DE"
    assert entity.supported_options is not None
    assert set(entity.supported_options) == {"voice", ATTR_WHISPER}
    voices = entity.async_get_supported_voices("de-DE")
    assert voices is not None
    assert voices[0].voice_id == "v1"




