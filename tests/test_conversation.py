"""Tests for the conversation platform (payload, messages, streaming, wiring)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from freezegun import freeze_time
from homeassistant.components import conversation
from homeassistant.components.conversation import (
    AssistantContent,
    ChatLog,
    ConversationInput,
    SystemContent,
    ToolResultContent,
    UserContent,
)
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import floor_registry as fr
from homeassistant.helpers import llm
from pytest_homeassistant.common import MockConfigEntry

from custom_components.myjarvis_webhook_conversation.const import (
    CONF_ENABLE_STREAMING,
    CONF_MODEL,
    CONF_OUTPUT_FIELD,
    CONF_WEBHOOK_URL,
    DOMAIN,
)
from custom_components.myjarvis_webhook_conversation.conversation import (
    WebhookConversationEntity,
)
from custom_components.myjarvis_webhook_conversation.whisper_state import (
    WhisperStateStore,
)

from .conftest import (
    WEBHOOK_URL,
    conversation_subentry_data,
    make_subentry,
    setup_entry,
)


async def _get_entity(hass: HomeAssistant, entry: MockConfigEntry) -> WebhookConversationEntity:
    from homeassistant.helpers import entity_registry as er

    subentry_id = next(iter(entry.subentries))
    entity_id = er.async_get(hass).async_get_entity_id("conversation", DOMAIN, subentry_id)
    assert entity_id is not None
    entity = hass.data["conversation"].get_entity(entity_id)
    assert isinstance(entity, WebhookConversationEntity)
    return entity


def _sent_payload(aioclient_mock: Any) -> dict[str, Any]:
    method, url, data, headers = aioclient_mock.mock_calls[-1]
    return json.loads(data) if isinstance(data, (str, bytes, bytearray)) else data


def _post_response(reason: str = "OK") -> Any:
    return {"reason": reason}


@pytest.fixture
async def conversation_entry(hass: HomeAssistant) -> MockConfigEntry:
    """Set up an entry with a non-streaming conversation subentry."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "conversation",
                conversation_subentry_data(),
                title="Test conversation",
            )
        ],
    )
    await setup_entry(hass, entry)
    return entry


@pytest.fixture
async def streaming_entry(hass: HomeAssistant) -> MockConfigEntry:
    """Set up an entry with a streaming conversation subentry."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "conversation",
                conversation_subentry_data(**{CONF_ENABLE_STREAMING: True}),
                title="Test conversation",
            )
        ],
    )
    await setup_entry(hass, entry)
    return entry


def _conversation_input(
    text: str = "Wie warm ist es?",
    conversation_id: str | None = "conv-1",
    agent_id: str | None = None,
    device_id: str | None = None,
    satellite_id: str | None = None,
) -> ConversationInput:
    return ConversationInput(
        text=text,
        context=Context(),
        conversation_id=conversation_id,
        device_id=device_id,
        satellite_id=satellite_id,
        language="de-DE",
        agent_id=agent_id or "conversation.test_conversation",
    )


def _make_chat_log(
    hass: HomeAssistant,
    items: list[Any] | None = None,
    conversation_id: str = "conv-1",
) -> ChatLog:
    chat_log = ChatLog(hass, conversation_id)
    # ChatLog starts with a default SystemContent at index 0; replace it so the
    # content exactly mirrors the provided items.
    chat_log.content = list(items or [])
    return chat_log


# ---------------------------------------------------------------------------
# Non-streaming conversation
# ---------------------------------------------------------------------------


async def test_successful_conversation_sets_assistant_content(
    hass: HomeAssistant,
    aioclient_mock: Any,
    conversation_entry: MockConfigEntry,
) -> None:
    """A non-streaming answer is added to the conversation."""
    aioclient_mock.post(
        WEBHOOK_URL,
        json={"output": "Es sind 21 Grad."},
        headers={"Content-Type": "application/json"},
    )

    result = await conversation.async_converse(
        hass,
        "Wie warm ist es?",
        "conv-1",
        Context(),
        agent_id="conversation.test_conversation",
        language="de-DE",
    )

    assert result.response.speech["plain"]["speech"] == "Es sind 21 Grad."
    payload = _sent_payload(aioclient_mock)
    assert payload["query"] == "Wie warm ist es?"
    assert payload["conversation_id"] == "conv-1"
    assert payload["model"] == "test/model"
    assert payload["profile"] == "default"
    assert payload["language"] == "de-DE"


async def test_custom_output_field(
    hass: HomeAssistant,
    aioclient_mock: Any,
) -> None:
    """The configured output field name is honoured."""

    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "conversation",
                conversation_subentry_data(**{CONF_OUTPUT_FIELD: "answer"}),
                title="Test conversation",
            )
        ],
    )
    await setup_entry(hass, entry)
    aioclient_mock.post(
        WEBHOOK_URL,
        json={"answer": "Custom field answer"},
        headers={"Content-Type": "application/json"},
    )

    result = await conversation.async_converse(
        hass,
        "Frage",
        "conv-1",
        Context(),
        agent_id="conversation.test_conversation",
        language="de-DE",
    )

    assert result.response.speech["plain"]["speech"] == "Custom field answer"


async def test_missing_output_field_raises_error(
    hass: HomeAssistant,
    aioclient_mock: Any,
    conversation_entry: MockConfigEntry,
) -> None:
    """A response without the output field is reported as an error."""
    aioclient_mock.post(
        WEBHOOK_URL,
        json={"other": "nope"},
        headers={"Content-Type": "application/json"},
    )

    result = await conversation.async_converse(
        hass,
        "Frage",
        "conv-1",
        Context(),
        agent_id="conversation.test_conversation",
        language="de-DE",
    )

    assert result.response.error_code is not None
    assert "Invalid webhook response" in result.response.speech["plain"]["speech"]


async def test_http_error_raises_error(
    hass: HomeAssistant,
    aioclient_mock: Any,
    conversation_entry: MockConfigEntry,
) -> None:
    """A non-200 HTTP response results in an error response."""
    resp = aioclient_mock.request(
        "post", WEBHOOK_URL, status=500, text="boom"
    )
    resp.reason = "Internal Server Error"

    result = await conversation.async_converse(
        hass,
        "Frage",
        "conv-1",
        Context(),
        agent_id="conversation.test_conversation",
        language="de-DE",
    )

    assert result.response.error_code is not None
    assert "HTTP 500" in result.response.speech["plain"]["speech"]


async def test_model_missing_reports_error(
    hass: HomeAssistant,
    aioclient_mock: Any,
) -> None:
    """A conversation subentry without a model fails, but does not crash setup."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "conversation",
                conversation_subentry_data(**{CONF_MODEL: ""}),
                title="Test conversation",
            )
        ],
    )
    await setup_entry(hass, entry)

    result = await conversation.async_converse(
        hass,
        "Frage",
        "conv-1",
        Context(),
        agent_id="conversation.test_conversation",
        language="de-DE",
    )

    assert result.response.error_code is not None
    assert "model" in result.response.speech["plain"]["speech"]


# ---------------------------------------------------------------------------
# Streaming conversation
# ---------------------------------------------------------------------------


async def test_streaming_response_is_collected(
    hass: HomeAssistant,
    aioclient_mock: Any,
    streaming_entry: MockConfigEntry,
) -> None:
    """Streaming items are concatenated into the final answer."""
    lines = "\n".join(
        [
            json.dumps({"type": "begin"}),
            json.dumps({"type": "item", "content": "Hallo "}),
            json.dumps({"type": "item", "content": "Welt"}),
            json.dumps({"type": "end"}),
        ]
    )
    aioclient_mock.post(
        WEBHOOK_URL, content=lines.encode(), headers={"Content-Type": "application/x-ndjson"}
    )

    result = await conversation.async_converse(
        hass,
        "Frage",
        "conv-1",
        Context(),
        agent_id="conversation.test_conversation",
        language="de-DE",
    )

    assert result.response.speech["plain"]["speech"] == "Hallo Welt"
    payload = _sent_payload(aioclient_mock)
    assert payload["stream"] is True


async def test_streaming_does_not_stop_at_end_event(
    hass: HomeAssistant,
    aioclient_mock: Any,
    streaming_entry: MockConfigEntry,
) -> None:
    """A second block after 'end' is still processed."""
    lines = "\n".join(
        [
            json.dumps({"type": "begin"}),
            json.dumps({"type": "item", "content": "Teil1 "}),
            json.dumps({"type": "end"}),
            json.dumps({"type": "begin"}),
            json.dumps({"type": "item", "content": "Teil2"}),
            json.dumps({"type": "end"}),
        ]
    )
    aioclient_mock.post(
        WEBHOOK_URL, content=lines.encode(), headers={"Content-Type": "application/x-ndjson"}
    )

    result = await conversation.async_converse(
        hass,
        "Frage",
        "conv-1",
        Context(),
        agent_id="conversation.test_conversation",
        language="de-DE",
    )

    assert result.response.speech["plain"]["speech"] == "Teil1 Teil2"


async def test_streaming_error_event_raises(
    hass: HomeAssistant,
    aioclient_mock: Any,
    streaming_entry: MockConfigEntry,
) -> None:
    """An error event aborts with an error response."""
    lines = "\n".join(
        [
            json.dumps({"type": "begin"}),
            json.dumps({"type": "error", "message": "Backend kaputt"}),
        ]
    )
    aioclient_mock.post(
        WEBHOOK_URL, content=lines.encode(), headers={"Content-Type": "application/x-ndjson"}
    )

    result = await conversation.async_converse(
        hass,
        "Frage",
        "conv-1",
        Context(),
        agent_id="conversation.test_conversation",
        language="de-DE",
    )

    assert result.response.error_code is not None
    assert "Backend kaputt" in result.response.speech["plain"]["speech"]


async def test_streaming_skips_invalid_json_line(
    hass: HomeAssistant,
    aioclient_mock: Any,
    streaming_entry: MockConfigEntry,
) -> None:
    """Invalid JSON lines are ignored, valid ones are still processed."""
    lines = "\n".join(
        [
            "not json at all",
            json.dumps({"type": "begin"}),
            json.dumps({"type": "item", "content": "OK"}),
            json.dumps({"type": "end"}),
        ]
    )
    aioclient_mock.post(
        WEBHOOK_URL, content=lines.encode(), headers={"Content-Type": "application/x-ndjson"}
    )

    result = await conversation.async_converse(
        hass,
        "Frage",
        "conv-1",
        Context(),
        agent_id="conversation.test_conversation",
        language="de-DE",
    )

    assert result.response.speech["plain"]["speech"] == "OK"


async def test_streaming_http_error(
    hass: HomeAssistant,
    aioclient_mock: Any,
    streaming_entry: MockConfigEntry,
) -> None:
    """A non-200 response in streaming mode is an error."""
    resp = aioclient_mock.request("post", WEBHOOK_URL, status=503, text="unavailable")
    resp.reason = "Service Unavailable"

    result = await conversation.async_converse(
        hass,
        "Frage",
        "conv-1",
        Context(),
        agent_id="conversation.test_conversation",
        language="de-DE",
    )

    assert result.response.error_code is not None
    assert "HTTP 503" in result.response.speech["plain"]["speech"]


async def test_streaming_tool_calls_are_histored_not_executed(
    hass: HomeAssistant,
    aioclient_mock: Any,
    streaming_entry: MockConfigEntry,
) -> None:
    """Tool calls/results become external chat log entries, not HA actions."""
    called = []
    hass.services.async_register(
        "test", "do_something", lambda call: called.append(call)
    )

    lines = "\n".join(
        [
            json.dumps({"type": "begin"}),
            json.dumps(
                {
                    "type": "tool_calls",
                    "tool_calls": [
                        {
                            "id": "call-1",
                            "name": "test__do_something",
                            "arguments": {"x": 1},
                        }
                    ],
                }
            ),
            json.dumps(
                {
                    "type": "tool_result",
                    "tool_call_id": "call-1",
                    "tool_name": "test__do_something",
                    "content": [{"text": "done"}],
                }
            ),
            json.dumps({"type": "item", "content": "Fertig"}),
            json.dumps({"type": "end"}),
        ]
    )
    aioclient_mock.post(
        WEBHOOK_URL, content=lines.encode(), headers={"Content-Type": "application/x-ndjson"}
    )

    result = await conversation.async_converse(
        hass,
        "Frage",
        "conv-1",
        Context(),
        agent_id="conversation.test_conversation",
        language="de-DE",
    )

    assert result.response.speech["plain"]["speech"] == "Fertig"
    assert called == []


@pytest.mark.parametrize(
    ("chunk", "expected"),
    [
        (
            {"type": "tool_result", "tool_call_id": "c", "tool_name": "t", "content": [{"json": {"a": 1}}]},
            {"a": 1},
        ),
        (
            {"type": "tool_result", "tool_call_id": "c", "tool_name": "t", "content": [{"text": "abc"}]},
            {"text": "abc"},
        ),
        (
            {"type": "tool_result", "tool_call_id": "c", "tool_name": "t", "content": "abc"},
            {"text": "abc"},
        ),
        (
            {"type": "tool_result", "tool_call_id": "c", "tool_name": "t", "content": [1, 2]},
            {"content": [1, 2]},
        ),
        (
            {
                "type": "tool_result",
                "tool_call_id": "c",
                "tool_name": "t",
                "content": [{"unexpected": 1}],
            },
            {"content": [{"unexpected": 1}]},
        ),
        (
            {"type": "tool_result", "tool_call_id": "c", "tool_name": "t", "content": {"a": 2}},
            {"a": 2},
        ),
    ],
    ids=["json", "single-text", "plain-string", "list", "unknown-single-dict", "dict"],
)
async def test_tool_result_delta_mapping(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
    chunk: dict[str, Any],
    expected: dict[str, Any],
) -> None:
    """Tool result content is mapped into llm.ToolResult data."""
    entity = await _get_entity(hass, conversation_entry)

    async def _fake_stream(payload: Any):
        yield chunk

    entity._send_payload_streaming = _fake_stream 

    deltas = []
    async for delta in entity._transform_webhook_stream({}):
        deltas.append(delta)

    tool_result = [d for d in deltas if d.get("role") == "tool_result"][0]
    assert tool_result["tool_call_id"] == "c"
    assert tool_result["tool_name"] == "t"
    assert tool_result["result"].data == expected


async def test_tool_calls_are_external(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
) -> None:
    """Streamed tool calls are marked external=True."""
    entity = await _get_entity(hass, conversation_entry)

    async def _fake_stream(payload: Any):
        yield {
            "type": "tool_calls",
            "tool_calls": [
                {"id": "c1", "name": "svc", "arguments": {"a": 1}},
            ],
        }

    entity._send_payload_streaming = _fake_stream 

    deltas = []
    async for delta in entity._transform_webhook_stream({}):
        deltas.append(delta)

    tool_calls = [d for d in deltas if "tool_calls" in d][0]["tool_calls"]
    assert len(tool_calls) == 1
    assert tool_calls[0].external is True
    assert tool_calls[0].id == "c1"
    assert tool_calls[0].tool_name == "svc"
    assert tool_calls[0].tool_args == {"a": 1}


# ---------------------------------------------------------------------------
# messages slicing contract
# ---------------------------------------------------------------------------


def _system() -> SystemContent:
    return SystemContent(content="SYSTEM PROMPT")


def _user(text: str) -> UserContent:
    return UserContent(content=text)


def _assistant(text: str | None) -> AssistantContent:
    return AssistantContent(agent_id="test", content=text)


async def test_build_payload_sends_history_without_system_and_current(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
) -> None:
    """Only completed history is sent; system and current turn are excluded."""
    entity = await _get_entity(hass, conversation_entry)
    chat_log = _make_chat_log(
        hass,
        [
            _system(),
            _user("User 1"),
            _assistant("Assistant 1"),
            _user("User 2"),
            _assistant("Assistant 2"),
            _user("Current"),
        ],
    )

    payload = entity._build_payload(chat_log)

    assert payload["messages"] == [
        {"role": "user", "content": "User 1"},
        {"role": "assistant", "content": "Assistant 1"},
        {"role": "user", "content": "User 2"},
        {"role": "assistant", "content": "Assistant 2"},
    ]


async def test_build_payload_first_turn_sends_no_history(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
) -> None:
    """With only system + current user content, history is empty."""
    entity = await _get_entity(hass, conversation_entry)
    chat_log = _make_chat_log(hass, [_system(), _user("Current")])

    payload = entity._build_payload(chat_log)

    assert payload["messages"] == []


async def test_build_payload_retains_tool_call_and_result_history(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
) -> None:
    """Tool call/result entries in past turns are preserved in history."""
    entity = await _get_entity(hass, conversation_entry)
    tool_call = llm.ToolInput(
        id="call-1", tool_name="foo", tool_args={"a": 1}, external=True
    )
    chat_log = _make_chat_log(
        hass,
        [
            _system(),
            _user("Turn 1"),
            AssistantContent(agent_id="test", content=None, tool_calls=[tool_call]),
            ToolResultContent(
                agent_id="test",
                tool_call_id="call-1",
                tool_name="foo",
                result=llm.ToolResult(data={"text": "result"}),
            ),
            _user("Turn 2"),
            _assistant("Assistant 2"),
            _user("Current"),
        ],
    )

    payload = entity._build_payload(chat_log)

    assert payload["messages"] == [
        {"role": "user", "content": "Turn 1"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "call-1", "name": "foo", "arguments": {"a": 1}}
            ],
        },
        {
            "role": "tool_result",
            "content": json.dumps({"text": "result"}),
            "tool_call_id": "call-1",
            "tool_name": "foo",
        },
        {"role": "user", "content": "Turn 2"},
        {"role": "assistant", "content": "Assistant 2"},
    ]


async def test_build_payload_requires_model(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
) -> None:
    """A missing model raises a clear error."""
    entity = await _get_entity(hass, conversation_entry)
    entity._model = ""

    with pytest.raises(Exception, match="model"):
        entity._build_payload(_make_chat_log(hass, [_system(), _user("x")]))


def test_convert_content_system_and_user_roles(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
) -> None:
    """System and user content convert into simple role/content messages."""
    entity = None
    # sync helper: build a subentry entity without hass needed
    from types import MappingProxyType
    from homeassistant.config_entries import ConfigSubentry

    entry = MockConfigEntry(domain=DOMAIN, version=2, data={})
    subentry = ConfigSubentry(
        data=MappingProxyType({CONF_WEBHOOK_URL: WEBHOOK_URL, CONF_MODEL: "m"}),
        subentry_type="conversation",
        title="t",
        unique_id=None,
    )
    entity = WebhookConversationEntity(entry, subentry)
    assert entity._convert_content_to_param(_system()) == {
        "role": "system",
        "content": "SYSTEM PROMPT",
    }
    assert entity._convert_content_to_param(_user("hi")) == {
        "role": "user",
        "content": "hi",
    }
    assert entity._convert_content_to_param(_assistant(None)) == {
        "role": "assistant",
        "content": "",
    }


def test_serialize_tool_result_fallbacks() -> None:
    """Non-JSON tool results fall back to repr instead of breaking the request."""
    from decimal import Decimal

    from custom_components.myjarvis_webhook_conversation.entity import (
        WebhookConversationLLMBaseEntity,
    )

    assert WebhookConversationLLMBaseEntity._serialize_tool_result(None) == ""

    class Weird:
        def __repr__(self) -> str:
            return "<weird>"

    serialized_weird = json.loads(
        WebhookConversationLLMBaseEntity._serialize_tool_result(Weird())
    )
    assert serialized_weird["repr"] == "<weird>"
    # Decimal is supported by HA's ExtendedJSONEncoder
    decimal_result = json.loads(
        WebhookConversationLLMBaseEntity._serialize_tool_result({"d": Decimal("1.5")})
    )
    assert decimal_result["d"] == {"__type": "<class 'decimal.Decimal'>", "repr": "Decimal('1.5')"}


# ---------------------------------------------------------------------------
# End-to-end payload wiring
# ---------------------------------------------------------------------------


async def test_end_to_end_payload_fields(
    hass: HomeAssistant,
    aioclient_mock: Any,
    conversation_entry: MockConfigEntry,
) -> None:
    """All context fields are filled in the sent payload."""
    device_registry = dr.async_get(hass)
    area_registry = ar.async_get(hass)
    floor_registry = fr.async_get(hass)

    floor = floor_registry.async_create("Erdgeschoss", level=0, aliases=["EG"])
    area = area_registry.async_create("Wohnzimmer", floor_id=floor.floor_id, aliases=["WZ"])
    device = device_registry.async_get_or_create(
        config_entry_id=conversation_entry.entry_id,
        identifiers={(DOMAIN, "dev-1")},
        name="My Device",
    )
    device_registry.async_update_device(device.id, area_id=area.id)

    aioclient_mock.post(
        WEBHOOK_URL,
        json={"output": "ok"},
        headers={"Content-Type": "application/json"},
    )
    aioclient_mock.post(
        WEBHOOK_URL,
        json={"output": "ok"},
        headers={"Content-Type": "application/json"},
    )

    await conversation.async_converse(
        hass,
        "Hallo",
        "conv-1",
        Context(),
        agent_id="conversation.test_conversation",
        language="de-DE",
        device_id=device.id,
    )

    payload = _sent_payload(aioclient_mock)
    assert payload["device_id"] == device.id
    assert payload["device_info"]["name"] == "My Device"
    assert payload["area"] == "Wohnzimmer"
    assert payload["user_id"] is None
    assert payload["user_name"] is None
    assert payload["agent_id"] == "conversation.test_conversation"


async def test_query_equals_last_user_message(
    hass: HomeAssistant,
    aioclient_mock: Any,
    conversation_entry: MockConfigEntry,
) -> None:
    """query is the current user message, not part of messages."""
    aioclient_mock.post(
        WEBHOOK_URL,
        json={"output": "ok"},
        headers={"Content-Type": "application/json"},
    )

    await conversation.async_converse(
        hass,
        "Aktuelle Frage",
        "conv-1",
        Context(),
        agent_id="conversation.test_conversation",
        language="de-DE",
    )

    payload = _sent_payload(aioclient_mock)
    assert payload["query"] == "Aktuelle Frage"
    assert all(m["content"] != "Aktuelle Frage" for m in payload["messages"])


async def test_second_turn_sends_first_turn_as_history(
    hass: HomeAssistant,
    aioclient_mock: Any,
    conversation_entry: MockConfigEntry,
) -> None:
    """The second turn includes the completed first turn in messages."""
    aioclient_mock.post(
        WEBHOOK_URL,
        json={"output": "Antwort 1"},
        headers={"Content-Type": "application/json"},
    )
    aioclient_mock.post(
        WEBHOOK_URL,
        json={"output": "Antwort 2"},
        headers={"Content-Type": "application/json"},
    )

    await conversation.async_converse(
        hass,
        "Frage 1",
        "conv-history",
        Context(),
        agent_id="conversation.test_conversation",
        language="de-DE",
    )
    await conversation.async_converse(
        hass,
        "Frage 2",
        "conv-history",
        Context(),
        agent_id="conversation.test_conversation",
        language="de-DE",
    )

    payload = _sent_payload(aioclient_mock)
    assert payload["query"] == "Frage 2"
    assert payload["messages"] == [
        {"role": "user", "content": "Frage 1"},
        {"role": "assistant", "content": "Antwort 1"},
    ]


# ---------------------------------------------------------------------------
# Home structure / exposed entities
# ---------------------------------------------------------------------------


def _setup_registries(hass: HomeAssistant) -> tuple[Any, Any, Any, Any]:
    return (
        ar.async_get(hass),
        er.async_get(hass),
        dr.async_get(hass),
        fr.async_get(hass),
    )


def _register_state(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    domain: str,
    object_id: str,
    name: str,
    *,
    area_id: str | None = None,
    device_id: str | None = None,
    aliases: list[str] | None = None,
) -> er.RegistryEntry:
    """Register an entity in the registry and create its state with the same ID."""
    entry = entity_registry.async_get_or_create(
        domain,
        "test",
        f"{domain}-{object_id}",
        suggested_object_id=object_id,
        has_entity_name=False,
        device_id=device_id,
    )
    changes: dict[str, Any] = {}
    if area_id is not None:
        changes["area_id"] = area_id
    if aliases:
        changes["aliases"] = aliases
    if changes:
        entry = entity_registry.async_update_entity(entry.entity_id, **changes)
    hass.states.async_set(entry.entity_id, "on", {"friendly_name": name})
    return entry


async def test_home_structure_contains_floors_rooms_and_entities(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Floor, room, aliases and entity names are serialized."""
    entity = await _get_entity(hass, conversation_entry)
    area_registry = ar.async_get(hass)
    device_registry = dr.async_get(hass)
    floor_registry = fr.async_get(hass)

    floor = floor_registry.async_create("Erdgeschoss", level=0, aliases=["EG"])
    area = area_registry.async_create("Wohnzimmer", floor_id=floor.floor_id, aliases=["WZ"])
    device = device_registry.async_get_or_create(
        config_entry_id=conversation_entry.entry_id,
        identifiers={(DOMAIN, "dev-x")},
    )
    device_registry.async_update_device(device.id, area_id=area.id)
    reg_entry = _register_state(
        hass,
        entity_registry,
        "light",
        "decke",
        "Decke",
        device_id=device.id,
        aliases=["Licht Decke"],
    )

    structure = json.loads(entity._get_home_structure_with_exposed_entities())

    assert structure["floors"][0]["name"] == "Erdgeschoss"
    assert structure["floors"][0]["aliases"] == ["EG"]
    assert structure["floors"][0]["level"] == 0
    room = structure["floors"][0]["rooms"][0]
    assert room["name"] == "Wohnzimmer"
    assert room["aliases"] == ["WZ"]
    assert room["devices"][0]["entity_id"] == reg_entry.entity_id
    assert "Decke" in room["devices"][0]["names"]
    assert "Licht Decke" in room["devices"][0]["names"]


async def test_home_structure_unassigned_entities(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Entities without floor or area are listed under unassigned."""
    entity = await _get_entity(hass, conversation_entry)
    area_registry = ar.async_get(hass)
    floor_registry = fr.async_get(hass)

    floor = floor_registry.async_create("Erdgeschoss", level=0)
    area_with_floor = area_registry.async_create("Küche", floor_id=floor.floor_id)
    area_without_floor = area_registry.async_create("Garage")

    e1 = _register_state(
        hass,
        entity_registry,
        "light",
        "kueche",
        "Küche Licht",
        area_id=area_with_floor.id,
    )
    e2 = _register_state(
        hass,
        entity_registry,
        "light",
        "garage",
        "Garage Licht",
        area_id=area_without_floor.id,
    )
    e3 = _register_state(hass, entity_registry, "light", "frei", "Frei Licht")

    structure = json.loads(entity._get_home_structure_with_exposed_entities())

    unassigned_ids = {e["entity_id"] for e in structure["unassigned"]}
    assert unassigned_ids == {e2.entity_id, e3.entity_id}
    assert structure["floors"][0]["rooms"][0]["devices"][0]["entity_id"] == e1.entity_id


async def test_home_structure_area_from_device(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Area is resolved through the device when the entity has none."""
    entity = await _get_entity(hass, conversation_entry)
    area_registry = ar.async_get(hass)
    device_registry = dr.async_get(hass)

    area = area_registry.async_create("Schlafzimmer")
    device = device_registry.async_get_or_create(
        config_entry_id=conversation_entry.entry_id,
        identifiers={(DOMAIN, "dev-area")},
    )
    device_registry.async_update_device(device.id, area_id=area.id)
    reg = _register_state(
        hass, entity_registry, "switch", "nacht", "Nachttisch", device_id=device.id
    )
    entity_registry.async_update_entity(reg.entity_id, area_id=None)

    structure = json.loads(entity._get_home_structure_with_exposed_entities())

    unassigned = structure["unassigned"]
    assert any(
        e["entity_id"] == reg.entity_id and e.get("area") == "Schlafzimmer"
        for e in unassigned
    )


async def test_home_structure_omits_non_exposed_and_attributes(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Non-exposed entities and volatile attributes are not sent."""
    entity = await _get_entity(hass, conversation_entry)
    area_registry = ar.async_get(hass)
    area = area_registry.async_create("Raum")

    e1 = _register_state(
        hass, entity_registry, "light", "exposed", "Exposed", area_id=area.id
    )
    e2 = _register_state(
        hass, entity_registry, "light", "hidden", "Hidden", area_id=area.id
    )
    entity_registry.async_update_entity_options(
        e2.entity_id, "conversation", {"should_expose": False}
    )
    hass.states.async_set(
        e1.entity_id, "on", {"brightness": 200, "color_temp": 300}
    )

    structure = json.loads(entity._get_home_structure_with_exposed_entities())
    serialized = json.dumps(structure)

    assert e1.entity_id in serialized
    assert e2.entity_id not in serialized
    assert "brightness" not in serialized


async def test_home_structure_empty_home(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
) -> None:
    """An empty home yields an empty floors list."""
    entity = await _get_entity(hass, conversation_entry)
    structure = json.loads(entity._get_home_structure_with_exposed_entities())
    assert structure == {"floors": []}


async def test_home_structure_area_with_deleted_floor_is_unassigned(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """An area whose floor no longer exists is listed as unassigned, not dropped."""
    entity = await _get_entity(hass, conversation_entry)
    area_registry = ar.async_get(hass)
    floor_registry = fr.async_get(hass)

    floor = floor_registry.async_create("Temporär", level=1)
    area = area_registry.async_create("Dachboden", floor_id=floor.floor_id)
    reg = _register_state(
        hass, entity_registry, "light", "boden", "Dachboden Licht", area_id=area.id
    )
    floor_registry.async_delete(floor.floor_id)

    structure = json.loads(entity._get_home_structure_with_exposed_entities())

    unassigned = {e["entity_id"]: e for e in structure["unassigned"]}
    assert reg.entity_id in unassigned
    assert unassigned[reg.entity_id]["area"] == "Dachboden"


async def test_no_user_message_raises(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
) -> None:
    """A chat log without user content raises a clear error."""
    from homeassistant.exceptions import HomeAssistantError

    entity = await _get_entity(hass, conversation_entry)
    chat_log = _make_chat_log(hass, [_system()])
    user_input = _conversation_input()

    with pytest.raises(HomeAssistantError, match="No user message"):
        await entity._async_handle_chat_log(user_input, chat_log)


async def test_converse_error_is_returned_as_result(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A ConverseError during prompt preparation becomes a ConversationResult."""
    from homeassistant.components.conversation import ConverseError, ChatLog
    from homeassistant.helpers import intent

    entity = await _get_entity(hass, conversation_entry)
    chat_log = _make_chat_log(hass, [_system(), _user("hi")])

    async def _raise(*args: Any, **kwargs: Any) -> None:
        intent_response = intent.IntentResponse(language="de-DE")
        intent_response.async_set_error(
            intent.IntentResponseErrorCode.UNKNOWN, "prompt kaputt"
        )
        raise ConverseError("prompt kaputt", "conv-1", intent_response)

    monkeypatch.setattr(ChatLog, "async_provide_llm_data", _raise)

    result = await entity._async_handle_message(_conversation_input(), chat_log)

    assert result.response.error_code is not None
    assert result.response.speech["plain"]["speech"] == "prompt kaputt"


# ---------------------------------------------------------------------------
# Whisper recording
# ---------------------------------------------------------------------------


@pytest.fixture
def whisper_device(hass: HomeAssistant):
    """Create a satellite device with a hassmic whisper sensor."""
    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)
    assert entity_registry is not None

    entry = MockConfigEntry(domain="test", data={})
    entry.add_to_hass(hass)
    device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("test", "echo-1")},
    )
    satellite = entity_registry.async_get_or_create(
        "assist_satellite", "test", "sat-whisper", device_id=device.id
    )
    sensor = entity_registry.async_get_or_create(
        "binary_sensor",
        "hassmic",
        "echo_last_request_whispered",
        suggested_object_id="echo_last_request_whispered",
        device_id=device.id,
    )
    return satellite.entity_id, sensor.entity_id


async def test_record_whisper_state_fresh_on(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
    whisper_device: tuple[str, str],
) -> None:
    """A fresh 'on' whisper sensor marks the conversation as whispered."""
    entity = await _get_entity(hass, conversation_entry)
    satellite_id, sensor_id = whisper_device

    with freeze_time("2026-01-01 12:00:00") as frozen:
        hass.states.async_set(sensor_id, "on")
        frozen.tick(5)
        store = WhisperStateStore()
        hass.data.setdefault(DOMAIN, {})["whisper_state"] = store
        chat_log = _make_chat_log(hass, [_system(), _user("hi")], "conv-w")
        entity._record_whisper_state(
            _conversation_input(
                conversation_id="conv-w", satellite_id=satellite_id
            ),
            chat_log,
        )

    assert store.peek("conv-w") is True


async def test_record_whisper_state_stale_on_is_false(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
    whisper_device: tuple[str, str],
) -> None:
    """A stale 'on' sensor (older than TTL) fails closed."""
    entity = await _get_entity(hass, conversation_entry)
    satellite_id, sensor_id = whisper_device

    with freeze_time("2026-01-01 12:00:00") as frozen:
        hass.states.async_set(sensor_id, "on")
        frozen.tick(31)
        store = WhisperStateStore()
        hass.data.setdefault(DOMAIN, {})["whisper_state"] = store
        chat_log = _make_chat_log(hass, [_system(), _user("hi")], "conv-w")
        entity._record_whisper_state(
            _conversation_input(
                conversation_id="conv-w", satellite_id=satellite_id
            ),
            chat_log,
        )

    assert store.peek("conv-w") is False


@pytest.mark.parametrize("state", ["off", "unknown", "unavailable"])
async def test_record_whisper_state_non_on_states(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
    whisper_device: tuple[str, str],
    state: str,
) -> None:
    """Any non-'on' sensor state means no whisper."""
    entity = await _get_entity(hass, conversation_entry)
    satellite_id, sensor_id = whisper_device

    hass.states.async_set(sensor_id, state)
    store = WhisperStateStore()
    hass.data.setdefault(DOMAIN, {})["whisper_state"] = store
    chat_log = _make_chat_log(hass, [_system(), _user("hi")], "conv-w")
    entity._record_whisper_state(
        _conversation_input(conversation_id="conv-w", satellite_id=satellite_id),
        chat_log,
    )

    assert store.peek("conv-w") is False


async def test_record_whisper_state_without_satellite_or_sensor(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
) -> None:
    """Missing satellite or sensor records False."""
    entity = await _get_entity(hass, conversation_entry)
    store = WhisperStateStore()
    hass.data.setdefault(DOMAIN, {})["whisper_state"] = store
    chat_log = _make_chat_log(hass, [_system(), _user("hi")], "conv-w")
    entity._record_whisper_state(
        _conversation_input(conversation_id="conv-w", satellite_id=None),
        chat_log,
    )
    assert store.peek("conv-w") is False

    chat_log2 = _make_chat_log(hass, [_system(), _user("hi")], "conv-w2")
    entity._record_whisper_state(
        _conversation_input(
            conversation_id="conv-w2", satellite_id="assist_satellite.unknown"
        ),
        chat_log2,
    )
    assert store.peek("conv-w2") is False


async def test_record_whisper_state_isolated_per_conversation(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
    whisper_device: tuple[str, str],
) -> None:
    """Whisper state for one conversation does not leak into another."""
    entity = await _get_entity(hass, conversation_entry)
    satellite_id, sensor_id = whisper_device

    with freeze_time("2026-01-01 12:00:00") as frozen:
        hass.states.async_set(sensor_id, "on")
        frozen.tick(1)
        store = WhisperStateStore()
        hass.data.setdefault(DOMAIN, {})["whisper_state"] = store
        chat_log = _make_chat_log(hass, [_system(), _user("hi")], "conv-a")
        entity._record_whisper_state(
            _conversation_input(conversation_id="conv-a", satellite_id=satellite_id),
            chat_log,
        )
        chat_log_b = _make_chat_log(hass, [_system(), _user("hi")], "conv-b")
        entity._record_whisper_state(
            _conversation_input(conversation_id="conv-b", satellite_id=None),
            chat_log_b,
        )

    assert store.peek("conv-a") is True
    assert store.peek("conv-b") is False


# ---------------------------------------------------------------------------
# Entity wiring
# ---------------------------------------------------------------------------


async def test_supports_streaming_flag(
    hass: HomeAssistant,
    conversation_entry: MockConfigEntry,
    streaming_entry: MockConfigEntry,
) -> None:
    """supports_streaming reflects the subentry setting."""
    entity = await _get_entity(hass, conversation_entry)
    assert entity.supports_streaming is False
    assert entity.supported_languages == "*"






