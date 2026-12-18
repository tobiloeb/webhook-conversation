"""Typed models for the webhook conversation integration payloads."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal, NotRequired, TypedDict

MessageRole = Literal["assistant", "system", "tool_result", "user"]


class WebhookConversationToolCall(TypedDict):
    """A single tool call item."""

    id: str
    name: str
    arguments: dict[str, Any]


class WebhookConversationMessage(TypedDict):
    """A single message item."""

    role: MessageRole
    content: str
    tool_calls: NotRequired[list[WebhookConversationToolCall]]
    tool_call_id: NotRequired[str]
    tool_name: NotRequired[str]


class WebhookConversationBinaryObject(TypedDict):
    """A single binary object."""

    name: str
    path: Path
    mime_type: str
    data: str


class WebhookConversationSTTWebSocketMetadata(TypedDict):
    """Metadata for the first STT websocket payload."""

    name: str
    mime_type: str
    language: str
    sample_rate: int
    bit_rate: int
    channels: int
    conversation_id: NotRequired[str]


class WebhookConversationPayload(TypedDict):
    """Base payload shared by webhook calls."""

    # common fields
    conversation_id: str
    messages: list[WebhookConversationMessage]
    query: str
    stream: bool

    # conversation fields
    agent_id: NotRequired[str]
    device_id: NotRequired[str | None]
    device_info: NotRequired[dict[str, Any] | None]
    exposed_entities: NotRequired[dict[str, Any] | None]
    language: NotRequired[str]
    user_id: NotRequired[str | None]
    user_name: NotRequired[str | None]
    area: NotRequired[str | None]
    # Profil-ID aus der Conversation-Konfiguration; der System-Prompt wird
    # ausschließlich aus dem Backend-Profil geladen (kein Prompt-Feld mehr).
    profile: NotRequired[str]
    # LLM-Modell-ID aus dem OpenRouter-Katalog (GET /api/agent/models).
    # Pflicht im Backend (422/400) — wird für Conversation und AI-Task von der
    # Entity-Konfiguration mitgesendet.
    model: str

    # task fields
    # Hinweis: "binary_objects", "structure" und "task_name" werden bewusst
    # nicht gesendet — das my-jarvis-Backend verarbeitet strukturierte
    # AI-Task-Ausgaben und Anhänge nicht (siehe README).


class WebhookTTSRequestPayload(TypedDict):
    """TTS request payload."""

    text: str
    language: str
    # Stimmen-ID aus dem Backend-Katalog (GET /api/tts/voices). Pflicht —
    # das Backend lehnt Requests ohne voice_id ab (kein Default).
    voice_id: str
    # True = Antwort flüstern (via conversation_id-Store aus dem hassmic-Sensor
    # bzw. explizite tts.speak-Option "whisper").
    whisper: NotRequired[bool]


class WebhookSTTRequestPayload(TypedDict):
    """STT request payload."""

    audio: WebhookConversationBinaryObject
    language: str
    conversation_id: NotRequired[str]
