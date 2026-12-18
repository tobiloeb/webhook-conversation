"""Tests for the STT platform (HTTP and WebSocket paths)."""

from __future__ import annotations

import base64
import io
import json
import wave
from typing import Any

import pytest
from homeassistant.components import stt
from homeassistant.core import HomeAssistant
from homeassistant.helpers import chat_session
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.myjarvis_webhook_conversation.const import (
    CONF_AUTH_TYPE,
    CONF_OUTPUT_FIELD,
    CONF_PASSWORD,
    CONF_USERNAME,
    CONF_WEBHOOK_URL,
    DOMAIN,
    AuthType,
)
from custom_components.myjarvis_webhook_conversation.stt import (
    WebhookConversationSTTEntity,
    _convert_to_wav,
)

from .conftest import (
    STT_WEBHOOK_URL,
    make_subentry,
    setup_entry,
    stt_subentry_data,
)

WS_URL = "ws://127.0.0.1:9/ws"


def _metadata(
    fmt: stt.AudioFormats = stt.AudioFormats.WAV,
    codec: stt.AudioCodecs = stt.AudioCodecs.PCM,
    language: str = "de-DE",
) -> stt.SpeechMetadata:
    return stt.SpeechMetadata(
        language=language,
        format=fmt,
        codec=codec,
        bit_rate=stt.AudioBitRates.BITRATE_16,
        sample_rate=stt.AudioSampleRates.SAMPLERATE_16000,
        channel=stt.AudioChannels.CHANNEL_MONO,
    )


async def _stream(*chunks: bytes):
    for chunk in chunks:
        yield chunk


def _sent_payload(aioclient_mock: Any) -> dict[str, Any]:
    method, url, data, headers = aioclient_mock.mock_calls[-1]
    return json.loads(data) if isinstance(data, (str, bytes, bytearray)) else data


async def _get_entity(
    hass: HomeAssistant, entry: MockConfigEntry
) -> WebhookConversationSTTEntity:
    subentry_id = next(iter(entry.subentries))
    entity_id = er.async_get(hass).async_get_entity_id("stt", DOMAIN, subentry_id)
    assert entity_id is not None
    entity = hass.data["stt"].get_entity(entity_id)
    assert isinstance(entity, WebhookConversationSTTEntity)
    return entity


@pytest.fixture
async def stt_entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry("stt", stt_subentry_data(), title="My STT")
        ],
    )
    await setup_entry(hass, entry)
    return entry


@pytest.fixture
async def stt_entity(
    hass: HomeAssistant, stt_entry: MockConfigEntry
) -> WebhookConversationSTTEntity:
    return await _get_entity(hass, stt_entry)


# ---------------------------------------------------------------------------
# Capability properties
# ---------------------------------------------------------------------------


async def test_capabilities(
    stt_entity: WebhookConversationSTTEntity,
) -> None:
    """Supported formats/codecs/languages are declared."""
    assert stt_entity.supported_languages == ["de-DE"]
    assert stt_entity.supported_formats == [stt.AudioFormats.WAV, stt.AudioFormats.OGG]
    assert stt_entity.supported_codecs == [stt.AudioCodecs.PCM, stt.AudioCodecs.OPUS]
    assert stt_entity.supported_bit_rates == [stt.AudioBitRates.BITRATE_16]
    assert stt_entity.supported_sample_rates == [
        stt.AudioSampleRates.SAMPLERATE_16000
    ]
    assert stt_entity.supported_channels == [stt.AudioChannels.CHANNEL_MONO]


# ---------------------------------------------------------------------------
# HTTP path
# ---------------------------------------------------------------------------


async def test_http_wav_is_wrapped_in_container(
    hass: HomeAssistant,
    aioclient_mock: Any,
    stt_entity: WebhookConversationSTTEntity,
) -> None:
    """Raw PCM for WAV input is wrapped in a WAV container before base64."""
    aioclient_mock.post(
        STT_WEBHOOK_URL,
        json={"output": "  Hallo Welt  "},
        headers={"Content-Type": "application/json"},
    )

    result = await stt_entity.async_process_audio_stream(
        _metadata(), _stream(b"\x01\x02", b"\x03\x04")
    )

    assert result.text == "Hallo Welt"
    assert result.result is stt.SpeechResultState.SUCCESS

    payload = _sent_payload(aioclient_mock)
    assert payload["language"] == "de-DE"
    raw = base64.b64decode(payload["audio"]["data"])
    with wave.open(io.BytesIO(raw), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 16000
        assert wf.readframes(4) == b"\x01\x02\x03\x04"
    assert payload["audio"]["name"] == "audio.wav"
    assert payload["audio"]["mime_type"] == "audio/wav"
    assert str(payload["audio"]["path"]) == "audio.wav"


async def test_http_ogg_is_passed_through_base64(
    hass: HomeAssistant,
    aioclient_mock: Any,
    stt_entity: WebhookConversationSTTEntity,
) -> None:
    """Non-WAV formats are base64-encoded without a WAV header."""
    aioclient_mock.post(
        STT_WEBHOOK_URL,
        json={"output": "Text"},
        headers={"Content-Type": "application/json"},
    )

    await stt_entity.async_process_audio_stream(
        _metadata(fmt=stt.AudioFormats.OGG, codec=stt.AudioCodecs.OPUS),
        _stream(b"OggSdata"),
    )

    payload = _sent_payload(aioclient_mock)
    assert base64.b64decode(payload["audio"]["data"]) == b"OggSdata"
    assert payload["audio"]["name"] == "audio.ogg"
    assert payload["audio"]["mime_type"] == "audio/ogg"


async def test_http_payload_includes_conversation_id(
    hass: HomeAssistant,
    aioclient_mock: Any,
    stt_entity: WebhookConversationSTTEntity,
) -> None:
    """The active chat session's conversation_id is sent."""
    aioclient_mock.post(
        STT_WEBHOOK_URL,
        json={"output": "Text"},
        headers={"Content-Type": "application/json"},
    )

    with chat_session.async_get_chat_session(hass, "conv-stt", context=None):
        await stt_entity.async_process_audio_stream(_metadata(), _stream(b"ab"))

    assert _sent_payload(aioclient_mock)["conversation_id"] == "conv-stt"


async def test_http_payload_omits_conversation_id_without_session(
    hass: HomeAssistant,
    aioclient_mock: Any,
    stt_entity: WebhookConversationSTTEntity,
) -> None:
    """Without session context, conversation_id is not sent."""
    aioclient_mock.post(
        STT_WEBHOOK_URL,
        json={"output": "Text"},
        headers={"Content-Type": "application/json"},
    )

    await stt_entity.async_process_audio_stream(_metadata(), _stream(b"ab"))

    assert "conversation_id" not in _sent_payload(aioclient_mock)


async def test_http_empty_transcript_is_success_none(
    hass: HomeAssistant,
    aioclient_mock: Any,
    stt_entity: WebhookConversationSTTEntity,
) -> None:
    """An empty string yields SUCCESS with text=None."""
    aioclient_mock.post(
        STT_WEBHOOK_URL,
        json={"output": ""},
        headers={"Content-Type": "application/json"},
    )

    result = await stt_entity.async_process_audio_stream(_metadata(), _stream(b"ab"))

    assert result.text is None
    assert result.result is stt.SpeechResultState.SUCCESS


async def test_http_missing_output_field_is_error(
    hass: HomeAssistant,
    aioclient_mock: Any,
    stt_entity: WebhookConversationSTTEntity,
) -> None:
    """Missing output field yields ERROR."""
    aioclient_mock.post(
        STT_WEBHOOK_URL,
        json={"other": "x"},
        headers={"Content-Type": "application/json"},
    )

    result = await stt_entity.async_process_audio_stream(_metadata(), _stream(b"ab"))

    assert result.text is None
    assert result.result is stt.SpeechResultState.ERROR


async def test_http_wrong_type_output_field_is_error(
    hass: HomeAssistant,
    aioclient_mock: Any,
    stt_entity: WebhookConversationSTTEntity,
) -> None:
    """Non-string output field yields ERROR."""
    aioclient_mock.post(
        STT_WEBHOOK_URL,
        json={"output": 123},
        headers={"Content-Type": "application/json"},
    )

    result = await stt_entity.async_process_audio_stream(_metadata(), _stream(b"ab"))

    assert result.result is stt.SpeechResultState.ERROR


async def test_http_non_200_is_error(
    hass: HomeAssistant,
    aioclient_mock: Any,
    stt_entity: WebhookConversationSTTEntity,
) -> None:
    """HTTP errors yield ERROR."""
    resp = aioclient_mock.request("post", STT_WEBHOOK_URL, status=500, text="boom")
    resp.reason = "Internal Server Error"

    result = await stt_entity.async_process_audio_stream(_metadata(), _stream(b"ab"))

    assert result.text is None
    assert result.result is stt.SpeechResultState.ERROR


async def test_http_connection_error_is_error(
    hass: HomeAssistant,
    aioclient_mock: Any,
    stt_entity: WebhookConversationSTTEntity,
) -> None:
    """Connection errors yield ERROR."""
    import aiohttp

    aioclient_mock.request(
        "post", STT_WEBHOOK_URL, exc=aiohttp.ClientConnectionError("nope")
    )

    result = await stt_entity.async_process_audio_stream(_metadata(), _stream(b"ab"))

    assert result.result is stt.SpeechResultState.ERROR


async def test_http_invalid_json_is_error(
    hass: HomeAssistant,
    aioclient_mock: Any,
    stt_entity: WebhookConversationSTTEntity,
) -> None:
    """Invalid JSON yields ERROR."""
    aioclient_mock.post(
        STT_WEBHOOK_URL, content=b"not json", headers={"Content-Type": "application/json"}
    )

    result = await stt_entity.async_process_audio_stream(_metadata(), _stream(b"ab"))

    assert result.result is stt.SpeechResultState.ERROR


async def test_custom_output_field_stt(
    hass: HomeAssistant,
    aioclient_mock: Any,
) -> None:
    """Custom output field is honoured for STT."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "stt",
                stt_subentry_data(**{CONF_OUTPUT_FIELD: "transcript"}),
                title="My STT",
            )
        ],
    )
    await setup_entry(hass, entry)
    entity = await _get_entity(hass, entry)
    aioclient_mock.post(
        STT_WEBHOOK_URL,
        json={"transcript": "Custom"},
        headers={"Content-Type": "application/json"},
    )

    result = await entity.async_process_audio_stream(_metadata(), _stream(b"ab"))

    assert result.text == "Custom"


async def test_basic_auth_header_on_http(
    hass: HomeAssistant,
    aioclient_mock: Any,
) -> None:
    """Basic auth is sent on the HTTP POST."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "stt",
                stt_subentry_data(
                    **{
                        CONF_AUTH_TYPE: AuthType.BASIC,
                        CONF_USERNAME: "user",
                        CONF_PASSWORD: "pass",
                    }
                ),
                title="My STT",
            )
        ],
    )
    await setup_entry(hass, entry)
    entity = await _get_entity(hass, entry)
    aioclient_mock.post(
        STT_WEBHOOK_URL,
        json={"output": "Text"},
        headers={"Content-Type": "application/json"},
    )

    await entity.async_process_audio_stream(_metadata(), _stream(b"ab"))

    _, _, _, headers = aioclient_mock.mock_calls[-1]
    expected = base64.b64encode(b"user:pass").decode()
    assert headers["Authorization"] == f"Basic {expected}"


# ---------------------------------------------------------------------------
# WAV conversion helper
# ---------------------------------------------------------------------------


def test_convert_to_wav_roundtrip() -> None:
    """_convert_to_wav builds a readable WAV container."""
    wav = _convert_to_wav(b"\x00" * 16000, 16000, 16, 1)
    with wave.open(io.BytesIO(wav), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 16000
        assert wf.getnframes() == 8000


# ---------------------------------------------------------------------------
# WebSocket path
# ---------------------------------------------------------------------------


class _FakeWS:
    def __init__(self, response: dict[str, Any] | Exception) -> None:
        self.sent_json: list[dict[str, Any]] = []
        self.sent_bytes: list[bytes] = []
        self._response = response

    async def send_json(self, data: dict[str, Any]) -> None:
        self.sent_json.append(data)

    async def send_bytes(self, data: bytes) -> None:
        self.sent_bytes.append(data)

    async def receive_json(self, timeout: int | None = None) -> dict[str, Any]:
        if isinstance(self._response, Exception):
            raise self._response
        return self._response

    async def __aenter__(self) -> _FakeWS:
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None


def _patch_ws_connect(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, ws: _FakeWS
) -> dict[str, Any]:
    from homeassistant.components import stt as _stt  # noqa: F401
    from custom_components.myjarvis_webhook_conversation import stt as stt_module

    captured: dict[str, Any] = {}

    class _FakeSession:
        def ws_connect(self, url: str, *, timeout: int, auth: Any) -> _FakeWS:
            captured.update(url=url, timeout=timeout, auth=auth)
            return ws

        def post(self, *args: Any, **kwargs: Any) -> Any:
            raise AssertionError("HTTP path must not be used")

    monkeypatch.setattr(
        stt_module,
        "async_get_clientsession",
        lambda hass: _FakeSession(),
    )
    return captured


async def test_websocket_flow(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """WebSocket: metadata, binary chunks, eof, then response JSON."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "stt",
                stt_subentry_data(**{CONF_WEBHOOK_URL: WS_URL}),
                title="My STT",
            )
        ],
    )
    await setup_entry(hass, entry)
    entity = await _get_entity(hass, entry)
    ws = _FakeWS({"output": "  Transkript  "})
    captured = _patch_ws_connect(hass, monkeypatch, ws)

    with chat_session.async_get_chat_session(hass, "conv-ws", context=None):
        result = await entity.async_process_audio_stream(
            _metadata(), _stream(b"\x01\x02", b"\x03")
        )

    assert result.text == "Transkript"
    assert result.result is stt.SpeechResultState.SUCCESS
    assert captured["url"] == WS_URL
    assert captured["timeout"] == 30
    assert captured["auth"] is None

    assert ws.sent_json[0] == {
        "name": "audio.pcm",
        "mime_type": "audio/pcm",
        "language": "de-DE",
        "sample_rate": 16000,
        "bit_rate": 16,
        "channels": 1,
        "conversation_id": "conv-ws",
    }
    assert ws.sent_bytes == [b"\x01\x02", b"\x03"]
    assert ws.sent_json[1] == {"type": "eof"}


async def test_websocket_ogg_metadata(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-WAV formats advertise audio/<format>."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "stt",
                stt_subentry_data(**{CONF_WEBHOOK_URL: WS_URL}),
                title="My STT",
            )
        ],
    )
    await setup_entry(hass, entry)
    entity = await _get_entity(hass, entry)
    ws = _FakeWS({"output": "ok"})
    _patch_ws_connect(hass, monkeypatch, ws)

    await entity.async_process_audio_stream(
        _metadata(fmt=stt.AudioFormats.OGG, codec=stt.AudioCodecs.OPUS),
        _stream(b"x"),
    )

    assert ws.sent_json[0]["name"] == "audio.ogg"
    assert ws.sent_json[0]["mime_type"] == "audio/ogg"


async def test_websocket_basic_auth(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Basic auth is passed to ws_connect."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "stt",
                stt_subentry_data(
                    **{
                        CONF_WEBHOOK_URL: WS_URL,
                        CONF_AUTH_TYPE: AuthType.BASIC,
                        CONF_USERNAME: "user",
                        CONF_PASSWORD: "pass",
                    }
                ),
                title="My STT",
            )
        ],
    )
    await setup_entry(hass, entry)
    entity = await _get_entity(hass, entry)
    ws = _FakeWS({"output": "ok"})
    captured = _patch_ws_connect(hass, monkeypatch, ws)

    await entity.async_process_audio_stream(_metadata(), _stream(b"x"))

    assert captured["auth"].login == "user"
    assert captured["auth"].password == "pass"


async def test_websocket_client_error_is_error(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Connection errors on the WebSocket yield ERROR."""
    import aiohttp

    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "stt",
                stt_subentry_data(**{CONF_WEBHOOK_URL: WS_URL}),
                title="My STT",
            )
        ],
    )
    await setup_entry(hass, entry)
    entity = await _get_entity(hass, entry)
    ws = _FakeWS(aiohttp.ClientConnectionError("nope"))
    _patch_ws_connect(hass, monkeypatch, ws)

    result = await entity.async_process_audio_stream(_metadata(), _stream(b"x"))

    assert result.result is stt.SpeechResultState.ERROR


async def test_websocket_value_error_is_error(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A ValueError while parsing the WebSocket response yields ERROR."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "stt",
                stt_subentry_data(**{CONF_WEBHOOK_URL: WS_URL}),
                title="My STT",
            )
        ],
    )
    await setup_entry(hass, entry)
    entity = await _get_entity(hass, entry)
    ws = _FakeWS(ValueError("broken"))
    _patch_ws_connect(hass, monkeypatch, ws)

    result = await entity.async_process_audio_stream(_metadata(), _stream(b"x"))

    assert result.result is stt.SpeechResultState.ERROR


async def test_websocket_invalid_response_is_error(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A response missing the output field yields ERROR."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "stt",
                stt_subentry_data(**{CONF_WEBHOOK_URL: WS_URL}),
                title="My STT",
            )
        ],
    )
    await setup_entry(hass, entry)
    entity = await _get_entity(hass, entry)
    ws = _FakeWS({"nope": True})
    _patch_ws_connect(hass, monkeypatch, ws)

    result = await entity.async_process_audio_stream(_metadata(), _stream(b"x"))

    assert result.result is stt.SpeechResultState.ERROR


async def test_timeout_comes_from_subentry(
    hass: HomeAssistant,
    aioclient_mock: Any,
) -> None:
    """STT uses the timeout from its subentry."""
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "stt",
                stt_subentry_data(**{CONF_WEBHOOK_URL: STT_WEBHOOK_URL, "timeout": 17}),
                title="My STT",
            )
        ],
    )
    await setup_entry(hass, entry)
    entity = await _get_entity(hass, entry)
    aioclient_mock.post(
        STT_WEBHOOK_URL,
        json={"output": "Text"},
        headers={"Content-Type": "application/json"},
    )

    session = async_get_clientsession(hass)
    original_request = session._request
    seen: dict[str, Any] = {}

    async def _capture(*args: Any, **kwargs: Any) -> Any:
        seen.update(kwargs)
        return await original_request(*args, **kwargs)

    session._request = _capture 
    await entity.async_process_audio_stream(_metadata(), _stream(b"ab"))

    assert seen["timeout"].total == 17

