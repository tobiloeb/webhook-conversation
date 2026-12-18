"""Shared fixtures for the MyJarvis webhook conversation tests."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.myjarvis_webhook_conversation.const import (
    CONF_ENABLE_STREAMING,
    CONF_MODEL,
    CONF_OUTPUT_FIELD,
    CONF_PROFILE,
    CONF_VOICE,
    CONF_WEBHOOK_URL,
    DEFAULT_OUTPUT_FIELD,
    DEFAULT_PROFILE,
    DOMAIN,
)

WEBHOOK_URL = "https://jarvis.example/api/agent/prompt"
STT_WEBHOOK_URL = "https://jarvis.example/api/stt"
TTS_WEBHOOK_URL = "https://jarvis.example/api/tts"


def conversation_subentry_data(**overrides: Any) -> dict[str, Any]:
    """Return subentry data for a conversation subentry."""
    data: dict[str, Any] = {
        CONF_WEBHOOK_URL: WEBHOOK_URL,
        CONF_OUTPUT_FIELD: DEFAULT_OUTPUT_FIELD,
        CONF_PROFILE: DEFAULT_PROFILE,
        CONF_MODEL: "test/model",
        CONF_ENABLE_STREAMING: False,
    }
    data.update(overrides)
    return data


def ai_task_subentry_data(**overrides: Any) -> dict[str, Any]:
    """Return subentry data for an AI task subentry."""
    data: dict[str, Any] = {
        CONF_WEBHOOK_URL: WEBHOOK_URL,
        CONF_OUTPUT_FIELD: DEFAULT_OUTPUT_FIELD,
        CONF_MODEL: "test/model",
        CONF_ENABLE_STREAMING: False,
    }
    data.update(overrides)
    return data


def stt_subentry_data(**overrides: Any) -> dict[str, Any]:
    """Return subentry data for an STT subentry."""
    data: dict[str, Any] = {
        CONF_WEBHOOK_URL: STT_WEBHOOK_URL,
        CONF_OUTPUT_FIELD: DEFAULT_OUTPUT_FIELD,
    }
    data.update(overrides)
    return data


def tts_subentry_data(**overrides: Any) -> dict[str, Any]:
    """Return subentry data for a TTS subentry."""
    data: dict[str, Any] = {
        CONF_WEBHOOK_URL: TTS_WEBHOOK_URL,
        CONF_VOICE: "voice-1",
    }
    data.update(overrides)
    return data


def make_subentry(
    subentry_type: str,
    data: dict[str, Any],
    title: str | None = None,
    unique_id: str | None = None,
) -> ConfigSubentryData:
    """Build a ConfigSubentryData dict for MockConfigEntry."""
    return ConfigSubentryData(
        data=data,
        subentry_type=subentry_type,
        title=title or f"Test {subentry_type}",
        unique_id=unique_id,
    )


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir: str) -> str:
    """Use an isolated writable configuration folder (TTS cache needs it)."""
    return hass_tmp_config_dir


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Return a v2 config entry with a conversation subentry."""
    return MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        title="Webhook Conversation for MyJarvis",
        subentries_data=[make_subentry("conversation", conversation_subentry_data())],
    )


@pytest.fixture(autouse=True)
async def _setup_homeassistant_component(hass: HomeAssistant) -> None:
    """The conversation component needs the core homeassistant component."""
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "homeassistant", {})


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Add an entry to hass and set it up."""
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
