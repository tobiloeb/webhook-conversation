"""AI Task platform for webhook conversation integration."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components import ai_task, conversation
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_OUTPUT_FIELD, DEFAULT_OUTPUT_FIELD
from .entity import WebhookConversationLLMBaseEntity

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up AI Task entity for webhook conversation."""
    for subentry in config_entry.subentries.values():
        if subentry.subentry_type != "ai_task":
            continue

        async_add_entities(
            [WebhookAITaskEntity(config_entry, subentry)],
            config_subentry_id=subentry.subentry_id,
        )


class WebhookAITaskEntity(WebhookConversationLLMBaseEntity, ai_task.AITaskEntity):
    """MyJarvis AI Task entity."""

    _attr_supported_features = ai_task.AITaskEntityFeature.GENERATE_DATA

    async def _async_generate_data(
        self,
        task: ai_task.GenDataTask,
        chat_log: conversation.ChatLog,
    ) -> ai_task.GenDataTaskResult:
        """
        Handle a generate data task.

        Hinweis: Strukturierte Ausgaben (``task.structure``) und Anhänge
        (``task.attachments``) werden bewusst nicht unterstützt — das
        my-jarvis-Backend verarbeitet beides nicht (siehe README).
        """
        payload = self._build_payload(chat_log)
        payload["query"] = task.instructions
        payload["profile"] = self._profile

        reply: Any
        if self._streaming_enabled:
            reply_parts = []
            async for chunk_data in self._send_payload_streaming(payload):
                if chunk_data.get("type") == "item" and "content" in chunk_data:
                    reply_parts.append(chunk_data["content"])
            reply = "".join(reply_parts)
        else:
            output_field: str = self._subentry.data.get(
                CONF_OUTPUT_FIELD, DEFAULT_OUTPUT_FIELD
            )
            result = await self._send_payload(payload)
            reply = result.get(output_field)

        text = reply if isinstance(reply, str) else str(reply)
        return ai_task.GenDataTaskResult(
            conversation_id=chat_log.conversation_id,
            data=text,
        )
