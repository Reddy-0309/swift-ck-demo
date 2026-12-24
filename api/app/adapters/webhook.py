"""How an event becomes a request. One adapter for each kind of listener.

``Signed`` follows the Standard Webhooks form. A chat tool needs only a class with ``write`` and a
line in ``ADAPTERS``: choosing it, sending, retries and the log are the same for all.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol


@dataclass(frozen=True)
class Event:
    id: str
    kind: str
    organisation: str
    at: datetime
    data: dict[str, Any]


@dataclass(frozen=True)
class Message:
    body: bytes
    headers: dict[str, str] = field(default_factory=dict)


class WebhookAdapter(Protocol):
    def write(self, event: Event, secret: str, sent_at: int) -> Message:
        """``sent_at`` is the time of this try, in seconds. A retry keeps the event's id."""


class Signed:
    def write(self, event: Event, secret: str, sent_at: int) -> Message:
        body = json.dumps(
            {
                "type": event.kind,
                "timestamp": event.at.isoformat(),
                "organisation": event.organisation,
                "data": event.data,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
        return Message(
            body,
            {
                "Content-Type": "application/json",
                "webhook-id": event.id,
                "webhook-timestamp": str(sent_at),
                "webhook-signature": f"v1,{sign(secret, event.id, sent_at, body)}",
            },
        )


def sign(secret: str, event_id: str, sent_at: int, body: bytes) -> str:
    key = base64.b64decode(secret.removeprefix("whsec_"))
    signed = f"{event_id}.{sent_at}.".encode() + body
    return base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()


ADAPTERS: dict[str, WebhookAdapter] = {"signed": Signed()}
