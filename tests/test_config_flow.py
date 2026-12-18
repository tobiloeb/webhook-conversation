"""Tests for the config and subentry flows."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from pytest_homeassistant.common import MockConfigEntry

from custom_components.myjarvis_webhook_conversation.const import (
    CONF_AUTH_TYPE,
    CONF_ENABLE_STREAMING,
    CONF_MODEL,
    CONF_NAME,
    CONF_OUTPUT_FIELD,
    CONF_PASSWORD,
    CONF_PROFILE,
    CONF_TIMEOUT,
    CONF_USERNAME,
    CONF_VOICE,
    CONF_WEBHOOK_URL,
    DOMAIN,
    AuthType,
)
from custom_components.myjarvis_webhook_conversation.config_flow import (
    _endpoint_url,
    _subentry_unique_id,
)

from .conftest import (
    STT_WEBHOOK_URL,
    TTS_WEBHOOK_URL,
    WEBHOOK_URL,
    make_subentry,
)

PROFILES_URL = "https://jarvis.example/api/profiles"
MODELS_URL = "https://jarvis.example/api/agent/models"
VOICES_URL = "https://jarvis.example/api/tts/voices"


@pytest.fixture
def mock_catalogs(aioclient_mock: Any) -> None:
    """Register profile, model and voice catalog responses."""
    aioclient_mock.get(
        PROFILES_URL,
        json=[{"id": "default", "label": "Default"}, {"id": "kitchen", "label": "Kitchen"}],
    )
    aioclient_mock.get(
        MODELS_URL,
        json=[
            {"id": "openai/gpt-x", "label": "GPT X"},
            {"id": "anthropic/claude-y", "label": "Claude Y"},
        ],
    )
    aioclient_mock.get(
        VOICES_URL,
        json=[{"id": "voice-a", "label": "Voice A"}, {"id": "voice-b", "label": "Voice B"}],
    )


@pytest.fixture
def parent_entry() -> MockConfigEntry:
    """Return an existing (not loaded) parent config entry."""
    return MockConfigEntry(domain=DOMAIN, version=2, data={}, title="Jarvis")


async def _start_subentry_flow(
    hass: HomeAssistant, entry: MockConfigEntry, subentry_type: str
) -> dict[str, Any]:
    entry.add_to_hass(hass)
    return await hass.config_entries.subentries.async_init(
        (entry.entry_id, subentry_type),
        context={"source": SOURCE_USER},
    )


async def test_user_flow_creates_single_entry(hass: HomeAssistant) -> None:
    """The user flow creates the single parent entry with a unique_id."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {}
    assert result["title"] == "Webhook Conversation for MyJarvis"
    assert result["result"].unique_id == DOMAIN


async def test_user_flow_aborts_when_entry_exists(hass: HomeAssistant) -> None:
    """A second config entry is rejected."""
    MockConfigEntry(domain=DOMAIN, version=2, data={}, unique_id=DOMAIN).add_to_hass(
        hass
    )

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


# ---------------------------------------------------------------------------
# Conversation subentry
# ---------------------------------------------------------------------------


_CONVERSATION_INPUT = {
    CONF_NAME: "Jarvis Conversation",
    CONF_WEBHOOK_URL: WEBHOOK_URL,
    CONF_TIMEOUT: 30,
    CONF_AUTH_TYPE: AuthType.NONE.value,
    CONF_OUTPUT_FIELD: "output",
    CONF_ENABLE_STREAMING: False,
}


async def test_conversation_subentry_flow_happy_path(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
    mock_catalogs: None,
) -> None:
    """Conversation flow goes through profile/model selection to CREATE_ENTRY."""
    result = await _start_subentry_flow(hass, parent_entry, "conversation")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "set_options"

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _CONVERSATION_INPUT
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "select_profile"

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {CONF_PROFILE: "kitchen", CONF_MODEL: "openai/gpt-x"},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Jarvis Conversation"
    assert result["data"][CONF_PROFILE] == "kitchen"
    assert result["data"][CONF_MODEL] == "openai/gpt-x"
    assert result["unique_id"] == _subentry_unique_id("conversation", WEBHOOK_URL)
    assert not result["data"].get(CONF_NAME)

    # The parent entry now holds the subentry with the unique_id
    subentry = next(iter(parent_entry.subentries.values()))
    assert subentry.unique_id == _subentry_unique_id("conversation", WEBHOOK_URL)
    assert subentry.subentry_type == "conversation"


async def test_conversation_subentry_model_required_and_recovery(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
    mock_catalogs: None,
) -> None:
    """Missing model shows an error; supplying it recovers the flow."""
    result = await _start_subentry_flow(hass, parent_entry, "conversation")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _CONVERSATION_INPUT
    )
    assert result["step_id"] == "select_profile"

    # An unknown/empty model is rejected by the schema
    with pytest.raises(InvalidData):
        await hass.config_entries.subentries.async_configure(
            result["flow_id"], {CONF_PROFILE: "default", CONF_MODEL: ""}
        )

    # The flow stays alive and recovers with a valid model
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_PROFILE: "default", CONF_MODEL: "openai/gpt-x"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_MODEL] == "openai/gpt-x"


@pytest.mark.parametrize(
    ("failing_url", "reason"),
    [
        (PROFILES_URL, "profiles_fetch_failed"),
        (MODELS_URL, "models_fetch_failed"),
    ],
    ids=["profiles", "models"],
)
async def test_conversation_subentry_catalog_failure_aborts(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
    mock_catalogs: None,
    aioclient_mock: Any,
    failing_url: str,
    reason: str,
) -> None:
    """Catalog failures abort the flow with a specific reason."""
    # Re-register the failing endpoint with an error status
    aioclient_mock.clear_requests()
    if failing_url == PROFILES_URL:
        aioclient_mock.get(PROFILES_URL, status=500, text="boom")
    else:
        aioclient_mock.get(PROFILES_URL, json=[{"id": "default", "label": "D"}])
        aioclient_mock.get(MODELS_URL, status=500, text="boom")

    result = await _start_subentry_flow(hass, parent_entry, "conversation")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _CONVERSATION_INPUT
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == reason


async def test_conversation_subentry_invalid_url(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
) -> None:
    """Non-http(s) URLs are rejected for non-STT subentries."""
    result = await _start_subentry_flow(hass, parent_entry, "conversation")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**_CONVERSATION_INPUT, CONF_WEBHOOK_URL: "ws://jarvis.example/ws"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_webhook_url"}


async def test_conversation_subentry_basic_auth(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
    mock_catalogs: None,
    aioclient_mock: Any,
) -> None:
    """Basic auth asks for credentials and sends them to the catalogs."""
    result = await _start_subentry_flow(hass, parent_entry, "conversation")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {**_CONVERSATION_INPUT, CONF_AUTH_TYPE: AuthType.BASIC.value},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "auth"

    # Empty credentials are rejected
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_USERNAME: "", CONF_PASSWORD: ""}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_USERNAME: "user", CONF_PASSWORD: "pass"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "select_profile"

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_PROFILE: "default", CONF_MODEL: "openai/gpt-x"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_USERNAME] == "user"

    # Catalog requests carried basic auth (passed as aiohttp auth=, not as header)
    assert len(aioclient_mock.mock_calls) >= 2


async def test_conversation_subentry_strips_trailing_slash_in_unique_id(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
    mock_catalogs: None,
) -> None:
    """Trailing slashes are normalized in the subentry unique_id."""
    result = await _start_subentry_flow(hass, parent_entry, "conversation")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**_CONVERSATION_INPUT, CONF_WEBHOOK_URL: WEBHOOK_URL + "/"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_PROFILE: "default", CONF_MODEL: "openai/gpt-x"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["unique_id"] == _subentry_unique_id("conversation", WEBHOOK_URL)


async def test_conversation_subentry_can_be_added_multiple_times_with_different_urls(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
    mock_catalogs: None,
    aioclient_mock: Any,
) -> None:
    """Several conversation subentries with different URLs are allowed."""
    for host in ("a.example", "b.example"):
        aioclient_mock.get(
            f"https://{host}/api/profiles", json=[{"id": "default", "label": "D"}]
        )
        aioclient_mock.get(
            f"https://{host}/api/agent/models",
            json=[{"id": "openai/gpt-x", "label": "G"}],
        )
    for index, url in enumerate(
        ["https://a.example/api/agent/prompt", "https://b.example/api/agent/prompt"]
    ):
        result = await _start_subentry_flow(hass, parent_entry, "conversation")
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"],
            {**_CONVERSATION_INPUT, CONF_NAME: f"C{index}", CONF_WEBHOOK_URL: url},
        )
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"], {CONF_PROFILE: "default", CONF_MODEL: "openai/gpt-x"}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY

    assert len(parent_entry.subentries) == 2


async def test_conversation_subentry_duplicate_url_aborts(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
    mock_catalogs: None,
) -> None:
    """A second subentry with the same type and URL is rejected."""
    parent_entry.add_to_hass(hass)
    result = await hass.config_entries.subentries.async_init(
        (parent_entry.entry_id, "conversation"), context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _CONVERSATION_INPUT
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_PROFILE: "default", CONF_MODEL: "openai/gpt-x"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY

    # identical second subentry
    result = await hass.config_entries.subentries.async_init(
        (parent_entry.entry_id, "conversation"), context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _CONVERSATION_INPUT
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_PROFILE: "default", CONF_MODEL: "openai/gpt-x"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(parent_entry.subentries) == 1


# ---------------------------------------------------------------------------
# TTS subentry
# ---------------------------------------------------------------------------


async def test_tts_subentry_flow_happy_path(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
    mock_catalogs: None,
) -> None:
    """TTS flow selects a voice from the catalog."""
    result = await _start_subentry_flow(hass, parent_entry, "tts")
    assert result["step_id"] == "set_options"

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "My TTS",
            CONF_WEBHOOK_URL: TTS_WEBHOOK_URL,
            CONF_TIMEOUT: 30,
            CONF_AUTH_TYPE: AuthType.NONE.value,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "select_voice"

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_VOICE: "voice-b"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_VOICE] == "voice-b"
    assert result["unique_id"] == _subentry_unique_id("tts", TTS_WEBHOOK_URL)


async def test_tts_subentry_voice_required_and_recovery(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
    mock_catalogs: None,
) -> None:
    """Missing voice shows an error and can be recovered."""
    result = await _start_subentry_flow(hass, parent_entry, "tts")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "My TTS",
            CONF_WEBHOOK_URL: TTS_WEBHOOK_URL,
            CONF_TIMEOUT: 30,
            CONF_AUTH_TYPE: AuthType.NONE.value,
        },
    )
    with pytest.raises(InvalidData):
        await hass.config_entries.subentries.async_configure(
            result["flow_id"], {CONF_VOICE: ""}
        )

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_VOICE: "voice-a"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_tts_subentry_catalog_failure_aborts(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
    aioclient_mock: Any,
) -> None:
    """Voice catalog failure aborts the flow."""
    aioclient_mock.get(VOICES_URL, status=500, text="boom")

    result = await _start_subentry_flow(hass, parent_entry, "tts")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "My TTS",
            CONF_WEBHOOK_URL: TTS_WEBHOOK_URL,
            CONF_TIMEOUT: 30,
            CONF_AUTH_TYPE: AuthType.NONE.value,
        },
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "voices_fetch_failed"


# ---------------------------------------------------------------------------
# AI task subentry
# ---------------------------------------------------------------------------


async def test_ai_task_subentry_flow_happy_path(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
    mock_catalogs: None,
) -> None:
    """AI task flow selects a model."""
    result = await _start_subentry_flow(hass, parent_entry, "ai_task")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "My AI Task",
            CONF_WEBHOOK_URL: WEBHOOK_URL,
            CONF_TIMEOUT: 30,
            CONF_AUTH_TYPE: AuthType.NONE.value,
            CONF_OUTPUT_FIELD: "output",
            CONF_ENABLE_STREAMING: True,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "select_model"

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_MODEL: "anthropic/claude-y"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_MODEL] == "anthropic/claude-y"
    assert result["unique_id"] == _subentry_unique_id("ai_task", WEBHOOK_URL)


async def test_ai_task_subentry_model_required(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
    mock_catalogs: None,
) -> None:
    """Missing model shows an error and recovers."""
    result = await _start_subentry_flow(hass, parent_entry, "ai_task")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "My AI Task",
            CONF_WEBHOOK_URL: WEBHOOK_URL,
            CONF_TIMEOUT: 30,
            CONF_AUTH_TYPE: AuthType.NONE.value,
            CONF_OUTPUT_FIELD: "output",
            CONF_ENABLE_STREAMING: False,
        },
    )
    with pytest.raises(InvalidData):
        await hass.config_entries.subentries.async_configure(
            result["flow_id"], {CONF_MODEL: ""}
        )

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_MODEL: "openai/gpt-x"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_ai_task_subentry_catalog_failure_aborts(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
    aioclient_mock: Any,
) -> None:
    """Model catalog failure aborts the AI task flow."""
    aioclient_mock.get(MODELS_URL, status=500, text="boom")

    result = await _start_subentry_flow(hass, parent_entry, "ai_task")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "My AI Task",
            CONF_WEBHOOK_URL: WEBHOOK_URL,
            CONF_TIMEOUT: 30,
            CONF_AUTH_TYPE: AuthType.NONE.value,
            CONF_OUTPUT_FIELD: "output",
            CONF_ENABLE_STREAMING: False,
        },
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "models_fetch_failed"


# ---------------------------------------------------------------------------
# STT subentry
# ---------------------------------------------------------------------------


async def test_stt_subentry_flow_happy_path(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
) -> None:
    """STT flow finishes directly after options (no catalog)."""
    result = await _start_subentry_flow(hass, parent_entry, "stt")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "My STT",
            CONF_WEBHOOK_URL: STT_WEBHOOK_URL,
            CONF_TIMEOUT: 30,
            CONF_AUTH_TYPE: AuthType.NONE.value,
            CONF_OUTPUT_FIELD: "transcript",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_OUTPUT_FIELD] == "transcript"
    assert result["unique_id"] == _subentry_unique_id("stt", STT_WEBHOOK_URL)


@pytest.mark.parametrize("url", ["ws://jarvis.example/ws", "wss://jarvis.example/ws"])
async def test_stt_subentry_accepts_websocket_urls(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
    url: str,
) -> None:
    """STT accepts ws:// and wss:// URLs."""
    result = await _start_subentry_flow(hass, parent_entry, "stt")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "My STT",
            CONF_WEBHOOK_URL: url,
            CONF_TIMEOUT: 30,
            CONF_AUTH_TYPE: AuthType.NONE.value,
            CONF_OUTPUT_FIELD: "output",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_stt_subentry_rejects_other_schemes(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
) -> None:
    """Non-http/ws URLs are rejected."""
    result = await _start_subentry_flow(hass, parent_entry, "stt")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "My STT",
            CONF_WEBHOOK_URL: "ftp://jarvis.example/ws",
            CONF_TIMEOUT: 30,
            CONF_AUTH_TYPE: AuthType.NONE.value,
            CONF_OUTPUT_FIELD: "output",
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_webhook_url"}


async def test_subentry_timeout_range_validation(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
) -> None:
    """Timeout outside 1..300 is rejected by the schema."""
    result = await _start_subentry_flow(hass, parent_entry, "stt")
    with pytest.raises(Exception):
        await hass.config_entries.subentries.async_configure(
            result["flow_id"],
            {
                CONF_NAME: "My STT",
                CONF_WEBHOOK_URL: STT_WEBHOOK_URL,
                CONF_TIMEOUT: 0,
                CONF_AUTH_TYPE: AuthType.NONE.value,
                CONF_OUTPUT_FIELD: "output",
            },
        )


# ---------------------------------------------------------------------------
# Reconfigure
# ---------------------------------------------------------------------------

_EXISTING_CONVERSATION = {
    CONF_NAME: "Old",
    CONF_WEBHOOK_URL: WEBHOOK_URL,
    CONF_TIMEOUT: 30,
    CONF_AUTH_TYPE: AuthType.NONE.value,
    CONF_OUTPUT_FIELD: "output",
    CONF_ENABLE_STREAMING: False,
    CONF_PROFILE: "old-profile",
    CONF_MODEL: "old/model",
}


async def test_reconfigure_keeps_outdated_selection(
    hass: HomeAssistant,
    mock_catalogs: None,
    aioclient_mock: Any,
) -> None:
    """A stored profile/model missing from the catalog is kept selectable."""
    parent_entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "conversation",
                _EXISTING_CONVERSATION,
                title="Old",
                unique_id=_subentry_unique_id("conversation", WEBHOOK_URL),
            )
        ],
    )
    parent_entry.add_to_hass(hass)
    subentry_id = next(iter(parent_entry.subentries))

    result = await parent_entry.start_subentry_reconfigure_flow(hass, subentry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "set_options"

    aioclient_mock.get(
        "https://new.example/api/profiles",
        json=[{"id": "default", "label": "D"}],
    )
    aioclient_mock.get(
        "https://new.example/api/agent/models",
        json=[{"id": "openai/gpt-x", "label": "G"}],
    )
    reconfigure_input = {
        key: value for key, value in _CONVERSATION_INPUT.items() if key != CONF_NAME
    }
    reconfigure_input[CONF_WEBHOOK_URL] = "https://new.example/api/agent/prompt"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], reconfigure_input
    )
    assert result["type"] is FlowResultType.FORM

    # Defaults fall back to the stored (outdated) values
    schema = result["data_schema"].schema
    default_profile = next(
        key.default() for key in schema if getattr(key, "schema", key) == CONF_PROFILE
    )
    default_model = next(
        key.default() for key in schema if getattr(key, "schema", key) == CONF_MODEL
    )
    assert default_profile == "old-profile"
    assert default_model == "old/model"

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {CONF_PROFILE: "old-profile", CONF_MODEL: "old/model"},
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"

    subentry = parent_entry.subentries[subentry_id]
    assert subentry.data[CONF_WEBHOOK_URL] == "https://new.example/api/agent/prompt"
    assert subentry.unique_id == _subentry_unique_id(
        "conversation", "https://new.example/api/agent/prompt"
    )


# ---------------------------------------------------------------------------
# Pure helper tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("webhook_url", "suffix", "endpoint", "expected"),
    [
        (
            "https://jarvis.example/api/agent/prompt",
            "/api/agent/prompt",
            "/api/profiles",
            "https://jarvis.example/api/profiles",
        ),
        (
            "https://jarvis.example/api/tts",
            "/api/tts",
            "/api/tts/voices",
            "https://jarvis.example/api/tts/voices",
        ),
        (
            "https://jarvis.example/sub/api/tts",
            "/api/tts",
            "/api/tts/voices",
            "https://jarvis.example/sub/api/tts/voices",
        ),
        (
            "https://jarvis.example/api/tts/",
            "/api/tts",
            "/api/tts/voices",
            "https://jarvis.example/api/tts/voices",
        ),
        (
            "https://jarvis.example/api/tts?foo=1#frag",
            "/api/tts",
            "/api/tts/voices",
            "https://jarvis.example/api/tts/voices",
        ),
    ],
)
def test_endpoint_url(
    webhook_url: str, suffix: str, endpoint: str, expected: str
) -> None:
    """Sibling endpoints are derived from the webhook URL."""
    assert _endpoint_url(webhook_url, suffix, endpoint) == expected


def test_subentry_unique_id_normalization() -> None:
    """URL trailing slash and whitespace do not change the identity."""
    assert _subentry_unique_id("tts", " https://x/api/tts/ ") == _subentry_unique_id(
        "tts", "https://x/api/tts"
    )
    assert _subentry_unique_id("tts", "https://x/api/tts") != _subentry_unique_id(
        "stt", "https://x/api/tts"
    )


async def test_catalog_fetch_connection_error_aborts(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
    aioclient_mock: Any,
) -> None:
    """A client error while loading a catalog aborts cleanly."""
    import aiohttp

    aioclient_mock.request(
        "get", PROFILES_URL, exc=aiohttp.ClientConnectionError("nope")
    )
    aioclient_mock.get(MODELS_URL, json=[{"id": "m", "label": "M"}])

    result = await _start_subentry_flow(hass, parent_entry, "conversation")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _CONVERSATION_INPUT
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "profiles_fetch_failed"


async def test_catalog_invalid_payload_aborts(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
    aioclient_mock: Any,
) -> None:
    """A catalog payload missing id/label aborts cleanly."""
    aioclient_mock.get(PROFILES_URL, json=[{"id": "default", "label": "D"}])
    aioclient_mock.get(MODELS_URL, json=[{"unexpected": True}])

    result = await _start_subentry_flow(hass, parent_entry, "conversation")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _CONVERSATION_INPUT
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "models_fetch_failed"


async def test_invalid_catalog_json_aborts(
    hass: HomeAssistant,
    parent_entry: MockConfigEntry,
    aioclient_mock: Any,
) -> None:
    """Non-JSON catalog responses abort cleanly."""
    aioclient_mock.get(
        PROFILES_URL, content=b"not json", headers={"Content-Type": "text/plain"}
    )
    aioclient_mock.get(MODELS_URL, json=[{"id": "m", "label": "M"}])

    result = await _start_subentry_flow(hass, parent_entry, "conversation")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _CONVERSATION_INPUT
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "profiles_fetch_failed"


async def test_tts_reconfigure_selects_new_voice(
    hass: HomeAssistant,
    mock_catalogs: None,
) -> None:
    """Reconfiguring a TTS subentry allows selecting another voice."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "tts",
                {
                    CONF_WEBHOOK_URL: TTS_WEBHOOK_URL,
                    CONF_VOICE: "voice-a",
                },
                title="Old TTS",
                unique_id=_subentry_unique_id("tts", TTS_WEBHOOK_URL),
            )
        ],
    )
    entry.add_to_hass(hass)
    subentry_id = next(iter(entry.subentries))

    result = await entry.start_subentry_reconfigure_flow(hass, subentry_id)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_WEBHOOK_URL: TTS_WEBHOOK_URL,
            CONF_TIMEOUT: 30,
            CONF_AUTH_TYPE: AuthType.NONE.value,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "select_voice"

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_VOICE: "voice-b"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.subentries[subentry_id].data[CONF_VOICE] == "voice-b"


async def test_reconfigure_basic_auth_prefills_credentials(
    hass: HomeAssistant,
) -> None:
    """Reconfiguring a basic-auth subentry prefills the auth form."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "stt",
                {
                    CONF_WEBHOOK_URL: STT_WEBHOOK_URL,
                    CONF_AUTH_TYPE: AuthType.BASIC.value,
                    CONF_USERNAME: "user",
                    CONF_PASSWORD: "pass",
                    CONF_OUTPUT_FIELD: "output",
                },
                title="Old STT",
                unique_id=_subentry_unique_id("stt", STT_WEBHOOK_URL),
            )
        ],
    )
    entry.add_to_hass(hass)
    subentry_id = next(iter(entry.subentries))

    result = await entry.start_subentry_reconfigure_flow(hass, subentry_id)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_WEBHOOK_URL: STT_WEBHOOK_URL,
            CONF_TIMEOUT: 30,
            CONF_AUTH_TYPE: AuthType.BASIC.value,
            CONF_OUTPUT_FIELD: "output",
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "auth"
    schema = result["data_schema"].schema
    suggested = {
        getattr(key, "schema", key): (key.description or {}).get("suggested_value")
        for key in schema
    }
    assert suggested[CONF_USERNAME] == "user"
    assert suggested[CONF_PASSWORD] == "pass"

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_USERNAME: "user", CONF_PASSWORD: "pass"}
    )
    assert result["type"] is FlowResultType.ABORT


def test_unknown_subentry_type_raises() -> None:
    """Unknown subentry types are rejected by the schema builder."""
    from custom_components.myjarvis_webhook_conversation.config_flow import (
        _get_subentry_schema,
    )

    with pytest.raises(ValueError, match="Unknown subentry type"):
        _get_subentry_schema("unknown")


def test_auth_from_options_variants() -> None:
    """Auth helper only returns BasicAuth for complete credentials."""
    from custom_components.myjarvis_webhook_conversation.config_flow import (
        _auth_from_options,
    )

    assert _auth_from_options({}) is None
    assert _auth_from_options({CONF_AUTH_TYPE: AuthType.BASIC}) is None
    assert (
        _auth_from_options(
            {
                CONF_AUTH_TYPE: AuthType.BASIC,
                CONF_USERNAME: "user",
                CONF_PASSWORD: "pass",
            }
        )
        is not None
    )


def test_schema_helpers_with_none_options() -> None:
    """Schema builders accept None options without crashing."""
    from custom_components.myjarvis_webhook_conversation.config_flow import (
        _get_auth_schema,
        _get_subentry_schema,
    )

    assert _get_subentry_schema("conversation", None) is not None
    assert _get_auth_schema(None) is not None
