from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .errors import MessageNotFound, ProviderUnavailable, RateLimited, WaitTimeout
from .models import Feature, Message, MessageSummary

if TYPE_CHECKING:
    from .client import Provider


@dataclass
class InboxState:
    """What a provider needs to get back into an inbox. Must stay JSON-serialisable."""

    address: str
    data: dict[str, Any] = field(default_factory=dict, repr=False)


class Inbox:
    """A temporary inbox. Create one with ``create_inbox`` or ``Provider.create_inbox``."""

    def __init__(self, provider: Provider, state: InboxState, returned: set[str] | None = None) -> None:
        self.provider = provider
        self._state = state
        self._returned = returned if returned is not None else set()
        self._owns_provider = False

    @property
    def address(self) -> str:
        return self._state.address

    @property
    def is_public(self) -> bool:
        """Whether anyone who knows the address can read this inbox."""
        return self.provider.public_inboxes

    def messages(self) -> list[MessageSummary]:
        """List the messages in the inbox, newest first."""
        return self.provider._list(self._state)

    def get(self, message: MessageSummary | str) -> Message:
        """Fetch a full message, given its summary or id."""
        return self.provider._fetch(self._state, _message_id(message))

    def wait_for_message(
        self,
        *,
        subject: str | None = None,
        sender: str | None = None,
        match: Callable[[Message], object] | None = None,
        timeout: float = 60,
        poll_interval: float | None = None,
    ) -> Message:
        """Return the oldest matching message this method has not returned before.

        Messages that arrived before the call count too. ``subject`` and ``sender`` are
        case-insensitive substrings; ``match`` gets the full message. Brief outages are
        ridden out. Raises ``WaitTimeout`` if nothing matches in time.
        """
        interval = self.provider.poll_interval if poll_interval is None else poll_interval
        deadline = time.monotonic() + timeout
        rejected: set[str] = set()

        while True:
            pause = interval
            problem: ProviderUnavailable | None = None
            try:
                message = self._next_match(subject, sender, match, rejected)
                if message is not None:
                    self._returned.add(message.id)
                    return message
            except ProviderUnavailable as error:
                problem = error
                if isinstance(error, RateLimited) and error.retry_after:
                    pause = max(pause, error.retry_after)

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                reason = f" (last error: {problem})" if problem else ""
                raise WaitTimeout(
                    f"no matching message for {self.address} within {timeout:g} seconds{reason}"
                ) from problem
            time.sleep(min(pause, remaining))

    def _next_match(
        self,
        subject: str | None,
        sender: str | None,
        match: Callable[[Message], object] | None,
        rejected: set[str],
    ) -> Message | None:
        for summary in reversed(self.messages()):
            if summary.id in self._returned or summary.id in rejected:
                continue
            if _contains(summary.subject, subject) and _contains(summary.sender, sender):
                try:
                    message = self.get(summary)
                except MessageNotFound:  # expired between listing and fetching
                    rejected.add(summary.id)
                    continue
                if match is None or match(message):
                    return message
            rejected.add(summary.id)
        return None

    def delete_message(self, message: MessageSummary | Message | str) -> None:
        self.provider._require(Feature.DELETE_MESSAGE)
        self.provider._delete_message(self._state, _message_id(message))

    def delete(self) -> None:
        """Delete the inbox itself from the service."""
        self.provider._require(Feature.DELETE_INBOX)
        self.provider._delete_inbox(self._state)

    def to_dict(self) -> dict[str, Any]:
        """Everything ``Provider.restore`` needs, as JSON-friendly data.

        Treat the result as a secret: for some providers it contains a password.
        """
        return {
            "version": 1,
            "provider": self.provider.name,
            "address": self.address,
            "data": dict(self._state.data),
            "returned": sorted(self._returned),
        }

    def close(self) -> None:
        """Close the connection, if this inbox came from ``tempmail_sdk.create_inbox``.

        Otherwise it belongs to the provider, which may have other inboxes open. The inbox
        itself is not deleted.
        """
        if self._owns_provider:
            self.provider.close()

    def __enter__(self) -> Inbox:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"<Inbox {self.address} ({self.provider.name})>"


def _message_id(message: MessageSummary | Message | str) -> str:
    return message if isinstance(message, str) else message.id


def _contains(text: str, wanted: str | None) -> bool:
    return wanted is None or wanted.casefold() in text.casefold()
