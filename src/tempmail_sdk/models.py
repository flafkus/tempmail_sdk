from __future__ import annotations

import enum
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from ._text import find_codes, find_links


class Feature(enum.Enum):
    """Things only some providers can do. See ``Provider.features``."""

    CUSTOM_NAME = "custom_name"
    CHOOSE_DOMAIN = "choose_domain"
    DELETE_MESSAGE = "delete_message"
    DELETE_INBOX = "delete_inbox"
    ATTACHMENTS = "attachments"


@dataclass(frozen=True)
class MessageSummary:
    """What a provider's inbox listing shows. Pass it to ``Inbox.get`` for the body."""

    id: str
    sender: str
    subject: str
    received_at: datetime | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)


@dataclass(frozen=True)
class Attachment:
    filename: str
    content_type: str
    _load: Callable[[], bytes] = field(repr=False, compare=False)

    def read(self) -> bytes:
        """Return the contents. Some providers download them at this point."""
        return self._load()


@dataclass(frozen=True)
class Message:
    id: str
    sender: str
    to: tuple[str, ...]
    subject: str
    received_at: datetime | None
    #: Plain text body. Derived from the HTML when the sender included no text.
    text: str = field(repr=False)
    html: str | None = field(default=None, repr=False)
    attachments: tuple[Attachment, ...] = ()
    #: The provider's own response, for anything not covered here.
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def links(self) -> list[str]:
        """Every distinct http(s) link in the message."""
        return find_links(self.text, self.html)

    @property
    def codes(self) -> list[str]:
        """Likely verification codes, best guess first. May contain false positives."""
        return find_codes(f"{self.subject}\n{self.text}")

    def find(self, pattern: str | re.Pattern[str]) -> str | None:
        """First match in the subject or text: group 1 if there is one, else the whole match."""
        match = re.search(pattern, f"{self.subject}\n{self.text}")
        if match is None:
            return None
        return match.group(1) if match.re.groups else match.group()
