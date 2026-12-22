"""Maildrop: https://docs.maildrop.cc"""

from __future__ import annotations

import email
import email.policy
from datetime import datetime
from email.message import EmailMessage
from typing import Any, cast

from .._text import html_to_text
from ..client import Provider
from ..errors import MessageNotFound, UnexpectedResponse
from ..inbox import InboxState
from ..models import Attachment, Feature, Message, MessageSummary

_DOMAIN = "maildrop.cc"

_LIST = "query($mailbox: String!) { inbox(mailbox: $mailbox) { id headerfrom subject date } }"
_FETCH = """query($mailbox: String!, $id: String!) {
  message(mailbox: $mailbox, id: $id) { id headerfrom rcptto subject date data html }
}"""
_DELETE = "mutation($mailbox: String!, $id: String!) { delete(mailbox: $mailbox, id: $id) }"


class Maildrop(Provider):
    """Has no accounts or sessions: every name is an inbox that anyone can open."""

    name = "maildrop"
    base_url = "https://api.maildrop.cc"
    features = frozenset({Feature.CUSTOM_NAME, Feature.DELETE_MESSAGE, Feature.ATTACHMENTS})
    public_inboxes = True

    def _domains(self) -> list[str]:
        return [_DOMAIN]

    def _create(self, name: str, domain: str | None) -> InboxState:
        return InboxState(f"{name}@{_DOMAIN}")

    def _list(self, state: InboxState) -> list[MessageSummary]:
        return self._parse(_parse_list, self._query(_LIST, state))

    def _fetch(self, state: InboxState, message_id: str) -> Message:
        data = self._query(_FETCH, state, id=message_id)
        if data.get("message") is None:
            raise MessageNotFound(f"no message {message_id!r} in {state.address}")
        return self._parse(_parse_message, data["message"])

    def _delete_message(self, state: InboxState, message_id: str) -> None:
        self._query(_DELETE, state, id=message_id)

    def _query(self, query: str, state: InboxState, **variables: str) -> dict[str, Any]:
        variables["mailbox"] = state.address.partition("@")[0]
        # Every query here, deletion included, can be repeated without harm.
        response = self._request("POST", "/graphql", safe=True, json={"query": query, "variables": variables})
        body = self._json(response)
        if not isinstance(body, dict) or body.get("errors") or not isinstance(body.get("data"), dict):
            problem = body.get("errors") if isinstance(body, dict) else body
            raise UnexpectedResponse(f"{self.name} rejected the query: {problem!r}")
        return cast("dict[str, Any]", body["data"])


def _parse_list(data: dict[str, Any]) -> list[MessageSummary]:
    return [
        MessageSummary(
            id=item["id"],
            sender=item["headerfrom"] or "",
            subject=item["subject"] or "",
            received_at=_parse_time(item["date"]),
            raw=item,
        )
        for item in data["inbox"] or []
    ]


def _parse_message(data: dict[str, Any]) -> Message:
    # "data" is the complete original email.
    source = (data["data"] or "").encode("utf-8", "surrogateescape")
    mail = email.message_from_bytes(source, policy=email.policy.default)
    html = _part_text(mail, "html") or data["html"] or None
    return Message(
        id=data["id"],
        sender=data["headerfrom"] or "",
        to=tuple(data["rcptto"] or ()),
        subject=data["subject"] or "",
        received_at=_parse_time(data["date"]),
        text=_part_text(mail, "plain") or html_to_text(html or ""),
        html=html,
        attachments=tuple(_parse_attachment(part) for part in mail.iter_attachments()),
        raw=data,
    )


def _part_text(mail: EmailMessage, kind: str) -> str:
    part = mail.get_body((kind,))
    if part is None:
        return ""
    try:
        return str(part.get_content()).strip()
    except LookupError:  # a charset Python does not know
        payload = cast(bytes, part.get_payload(decode=True))
        return payload.decode("utf-8", "replace").strip()


def _parse_attachment(part: EmailMessage) -> Attachment:
    def load() -> bytes:
        if part.get_content_maintype() in ("message", "multipart"):
            return b"".join(inner.as_bytes() for inner in part.iter_parts())
        return cast(bytes, part.get_payload(decode=True))

    return Attachment(part.get_filename() or "attachment", part.get_content_type(), load)


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))
