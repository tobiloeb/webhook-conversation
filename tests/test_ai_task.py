"""Tests for the AI task platform."""

from __future__ import annotations

import json
from typing import Any

import pytest
from homeassistant.components import ai_task
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import chat_session
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.myjarvis_webhook_conversation.const import (
    CONF_ENABLE_STREAMING,
    CONF_OUTPUT_FIELD,
    DOMAIN,
)
from custom_components.myjarvis_webhook_conversation.ai_task import WebhookAITaskEntity

from .conftest import (
    WEBHOOK_URL,
    ai_task_subentry_data,
    make_subentry,
    setup_entry,
)


async def _get_entity(
    hass: HomeAssistant, entry: MockConfigEntry
) -> WebhookAITaskEntity:
    subentry_id = next(iter(entry.subentries))
    entity_id = er.async_get(hass).async_get_entity_id(
        "ai_task", DOMAIN, subentry_id
    )
    assert entity_id is not None
    entity = hass.data["ai_task"].get_entity(entity_id)
    assert isinstance(entity, WebhookAITaskEntity)
    return entity


def _sent_payload(aioclient_mock: Any) -> dict[str, Any]:
    method, url, data, headers = aioclient_mock.mock_calls[-1]
    return json.loads(data) if isinstance(data, (str, bytes, bytearray)) else data


@pytest.fixture
async def ai_task_entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry("ai_task", ai_task_subentry_data(), title="My AI Task")
        ],
    )
    await setup_entry(hass, entry)
    return entry


@pytest.fixture
async def streaming_ai_task_entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "ai_task",
                ai_task_subentry_data(**{CONF_ENABLE_STREAMING: True}),
                title="My AI Task",
            )
        ],
    )
    await setup_entry(hass, entry)
    return entry


async def _run_task(
    hass: HomeAssistant, entity: WebhookAITaskEntity, instructions: str
) -> ai_task.GenDataTaskResult:
    task = ai_task.GenDataTask(name="test", instructions=instructions)
    with chat_session.async_get_chat_session(hass, "conv-ai", context=Context()):
        return await entity._async_generate_data(task, _chat_log(hass))


def _chat_log(hass: HomeAssistant):
    from homeassistant.components.conversation import ChatLog

    return ChatLog(hass, "conv-ai")


async def test_generate_data_non_streaming(
    hass: HomeAssistant,
    aioclient_mock: Any,
    ai_task_entry: MockConfigEntry,
) -> None:
    """Instructions become query; output field becomes result data."""
    entity = await _get_entity(hass, ai_task_entry)
    aioclient_mock.post(
        WEBHOOK_URL,
        json={"output": "Generated text"},
        headers={"Content-Type": "application/json"},
    )

    result = await _run_task(hass, entity, "Schreibe ein Gedicht")

    assert result.data == "Generated text"
    assert result.conversation_id == "conv-ai"
    payload = _sent_payload(aioclient_mock)
    assert payload["query"] == "Schreibe ein Gedicht"
    assert payload["model"] == "test/model"
    assert payload["stream"] is False


async def test_generate_data_streaming(
    hass: HomeAssistant,
    aioclient_mock: Any,
    streaming_ai_task_entry: MockConfigEntry,
) -> None:
    """Streaming items are concatenated."""
    entity = await _get_entity(hass, streaming_ai_task_entry)
    lines = "\n".join(
        [
            json.dumps({"type": "item", "content": "Hallo "}),
            json.dumps({"type": "item", "content": "Welt"}),
            json.dumps({"type": "end"}),
        ]
    )
    aioclient_mock.post(
        WEBHOOK_URL, content=lines.encode(), headers={"Content-Type": "application/x-ndjson"}
    )

    result = await _run_task(hass, entity, "Sag Hallo")

    assert result.data == "Hallo Welt"


async def test_generate_data_streaming_error(
    hass: HomeAssistant,
    aioclient_mock: Any,
    streaming_ai_task_entry: MockConfigEntry,
) -> None:
    """Streaming errors propagate as HomeAssistantError."""
    from homeassistant.exceptions import HomeAssistantError

    entity = await _get_entity(hass, streaming_ai_task_entry)
    lines = "\n".join(
        [
            json.dumps({"type": "error", "message": "kaputt"}),
        ]
    )
    aioclient_mock.post(
        WEBHOOK_URL, content=lines.encode(), headers={"Content-Type": "application/x-ndjson"}
    )

    with pytest.raises(HomeAssistantError, match="kaputt"):
        await _run_task(hass, entity, "Sag Hallo")


async def test_generate_data_missing_output_field(
    hass: HomeAssistant,
    aioclient_mock: Any,
    ai_task_entry: MockConfigEntry,
) -> None:
    """A response without the output field fails."""
    from homeassistant.exceptions import HomeAssistantError

    entity = await _get_entity(hass, ai_task_entry)
    aioclient_mock.post(
        WEBHOOK_URL,
        json={"nope": True},
        headers={"Content-Type": "application/json"},
    )

    with pytest.raises(HomeAssistantError, match="Invalid webhook response"):
        await _run_task(hass, entity, "Frage")


async def test_generate_data_custom_output_field(
    hass: HomeAssistant,
    aioclient_mock: Any,
) -> None:
    """Custom output field name is used."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        subentries_data=[
            make_subentry(
                "ai_task",
                ai_task_subentry_data(**{CONF_OUTPUT_FIELD: "result"}),
                title="My AI Task",
            )
        ],
    )
    await setup_entry(hass, entry)
    entity = await _get_entity(hass, entry)
    aioclient_mock.post(
        WEBHOOK_URL,
        json={"result": "Custom"},
        headers={"Content-Type": "application/json"},
    )

    result = await _run_task(hass, entity, "Frage")

    assert result.data == "Custom"


async def test_generate_data_missing_model_raises(
    hass: HomeAssistant,
    ai_task_entry: MockConfigEntry,
) -> None:
    """A missing model raises a clear error."""
    entity = await _get_entity(hass, ai_task_entry)
    entity._model = ""

    with pytest.raises(Exception, match="model"):
        await _run_task(hass, entity, "Frage")


async def test_generate_data_http_error(
    hass: HomeAssistant,
    aioclient_mock: Any,
    ai_task_entry: MockConfigEntry,
) -> None:
    """HTTP errors propagate."""
    from homeassistant.exceptions import HomeAssistantError

    entity = await _get_entity(hass, ai_task_entry)
    resp = aioclient_mock.request("post", WEBHOOK_URL, status=500, text="boom")
    resp.reason = "Internal Server Error"

    with pytest.raises(HomeAssistantError, match="HTTP 500"):
        await _run_task(hass, entity, "Frage")


async def test_entity_features_and_platform_setup(
    hass: HomeAssistant,
    ai_task_entry: MockConfigEntry,
) -> None:
    """Entity is set up and supports GENERATE_DATA."""
    entity = await _get_entity(hass, ai_task_entry)
    assert entity.supported_features & ai_task.AITaskEntityFeature.GENERATE_DATA
