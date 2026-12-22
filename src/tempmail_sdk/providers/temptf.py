"""temp.tf: https://temp.tf/document"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from .._text import html_to_text
from ..client import Provider
from ..errors import MessageNotFound, NoDomainsAvailable, UnexpectedResponse
from ..inbox import InboxState
from ..models import Attachment, Feature, Message, MessageSummary

#: Domains, and what the API calls them. high.edu.pl is undocumented, but is what it picks by default.
_DOMAINS = {
    "high.edu.pl": "high.edu.pl",
    "gmail.com": "gmail",
    "outlook.com": "outlook",
    "hotmail.com": "hotmail",
}


class TempTF(Provider):
    """Hands out aliases of shared mailboxes, such as ``someone+x7k2@gmail.com``."""

    name = "temptf"
    base_url = "https://temp.tf/api"
    features = frozenset({Feature.CHOOSE_DOMAIN, Feature.ATTACHMENTS})
    public_inboxes = True

    def _domains(self) -> list[str]:
        return list(_DOMAINS)

    def _create(self, name: str, domain: str | None) -> InboxState:
        # Always a plus alias: the API's dot-only Gmail addresses are reused, and arrive with
        # other people's mail in them.
        params = {"plus": "1"}
        if domain is not None:
            params["providers"] = _DOMAINS[domain]
        data = self._json(self._request("GET", "/account", params=params))
        address = self._parse(lambda body: body["email"], data)
        if address is None:
            raise NoDomainsAvailable(f"{self.name} has no {domain or 'free'} addresses at the moment")
        return InboxState(address)

    def _list(self, state: InboxState) -> list[MessageSummary]:
        return self._parse(lambda items: [_parse_summary(item) for item in items], self._messages(state))

    def _fetch(self, state: InboxState, message_id: str) -> Message:
        def load(attachment_id: str) -> bytes:
            params = {"email": state.address, "messageId": message_id, "attachmentId": attachment_id}
            response = self._request("GET", "/attachment", params=params)
            if response.status_code == 404:
                raise MessageNotFound(f"attachment {attachment_id!r} is gone")
            if not response.is_success:
                raise UnexpectedResponse(f"{self.name} answered with HTTP {response.status_code}")
            return response.content

        def parse(items: list[dict[str, Any]]) -> Message | None:
            found = (item for item in items if item["id"] == message_id)
            return next((_parse_message(item, state.address, load) for item in found), None)

        message = self._parse(parse, self._messages(state))
        if message is None:
            raise MessageNotFound(f"no message {message_id!r} in {state.address}")
        return message

    def _messages(self, state: InboxState) -> Any:
        """The whole inbox. The API has no way to ask for less, so this includes the bodies."""
        data = self._json(self._request("POST", "/check", safe=True, json={"email": state.address}))
        return self._parse(lambda body: body["data"], data)


def _parse_summary(data: dict[str, Any]) -> MessageSummary:
    return MessageSummary(
        id=data["id"],
        sender=data["from"] or "",
        subject=data["subject"] or "",
        received_at=_parse_time(data["date"]),
        raw=data,
    )


def _parse_message(data: dict[str, Any], address: str, load: Callable[[str], bytes]) -> Message:
    body = data["body"] or ""
    html = body if data["bodyContentType"] == "html" and body else None

    def attachment(item: dict[str, Any]) -> Attachment:
        content_type = item.get("contentType") or "application/octet-stream"
        return Attachment(item["name"] or "attachment", content_type, lambda: load(item["id"]))

    return Message(
        id=data["id"],
        sender=data["from"] or "",
        to=(address,),
        subject=data["subject"] or "",
        received_at=_parse_time(data["date"]),
        text=html_to_text(html) if html else body.strip(),
        html=html,
        attachments=tuple(attachment(item) for item in data.get("attachments") or []),
        raw=data,
    )


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))
