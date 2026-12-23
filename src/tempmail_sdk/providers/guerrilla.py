"""Guerrilla Mail: https://www.guerrillamail.com/GuerrillaMailAPI.html"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from html import unescape
from typing import Any

from .._text import html_to_text
from ..client import Provider
from ..errors import MessageNotFound
from ..inbox import InboxState
from ..models import Attachment, Feature, Message, MessageSummary

_PAGE_SIZE = 20
# Every inbox starts with a fake "Welcome to Guerrilla Mail" message under this id.
_WELCOME_ID = "1"


class GuerrillaMail(Provider):
    """Keeps mail for an hour. Anyone who picks the same name sees the same inbox."""

    name = "guerrillamail"
    base_url = "https://api.guerrillamail.com"
    features = frozenset(
        {Feature.CUSTOM_NAME, Feature.CHOOSE_DOMAIN, Feature.DELETE_MESSAGE, Feature.ATTACHMENTS}
    )
    public_inboxes = True

    def _domains(self) -> list[str]:
        # The API has no call for this; these are the ones offered on the website.
        # They all deliver to the same mailbox, so the choice only changes the address.
        return [
            "guerrillamailblock.com",
            "guerrillamail.com",
            "guerrillamail.info",
            "guerrillamail.biz",
            "guerrillamail.de",
            "guerrillamail.net",
            "guerrillamail.org",
            "sharklasers.com",
            "grr.la",
            "pokemail.net",
            "spam4.me",
        ]

    def _create(self, name: str, domain: str | None) -> InboxState:
        state = InboxState("", {"name": name})
        assigned = self._open_session(state)
        user, _, default_domain = assigned.partition("@")
        state.data["name"] = user
        state.address = f"{user}@{domain or default_domain}"
        return state

    def _list(self, state: InboxState) -> list[MessageSummary]:
        summaries: list[MessageSummary] = []
        while True:
            data = self._mailbox_call(state, "get_email_list", offset=len(summaries))
            page = self._parse(_parse_list, data)
            summaries += page
            if len(page) < _PAGE_SIZE:
                return [item for item in summaries if item.id != _WELCOME_ID]

    def _fetch(self, state: InboxState, message_id: str) -> Message:
        # Unlike a listing, this answers the same way for a lost session and a missing
        # message, so refresh the session once before giving up.
        data = self._call("fetch_email", email_id=message_id, sid_token=state.data.get("sid"))
        if not data:
            self._open_session(state)
            data = self._call("fetch_email", email_id=message_id, sid_token=state.data["sid"])
        if not data:
            raise MessageNotFound(f"no message {message_id!r} in {state.address}")

        def load(part: str) -> bytes:
            return self._download(state, message_id, part)

        return self._parse(lambda item: _parse_message(item, state.address, load), data)

    def _download(self, state: InboxState, message_id: str, part: str) -> bytes:
        # The API has no call for this, but the website's download link takes the same session.
        for attempt in range(2):
            if attempt:
                self._open_session(state)
            self._http.cookies.clear()
            response = self._request(
                "GET",
                "https://www.guerrillamail.com/inbox",
                params={
                    "get_att": "",
                    "email_id": message_id,
                    "part_id": part,
                    "sid_token": state.data["sid"],
                },
            )
            # Anything other than the file is answered with a web page.
            if response.is_success and "attachment" in response.headers.get("Content-Disposition", ""):
                return response.content
        raise MessageNotFound(f"attachment {part!r} of message {message_id!r} is not available")

    def _delete_message(self, state: InboxState, message_id: str) -> None:
        self._mailbox_call(state, "get_email_list", offset=0)  # makes sure the session is live
        self._call("del_email", **{"email_ids[]": message_id, "sid_token": state.data["sid"]})

    def _open_session(self, state: InboxState) -> str:
        """Point a new session at the mailbox and return the address it was given."""
        data = self._call("set_email_user", email_user=state.data["name"], lang="en")
        address, state.data["sid"] = self._parse(
            lambda item: (str(item["email_addr"]), str(item["sid_token"])), data
        )
        return address

    def _mailbox_call(self, state: InboxState, function: str, **params: Any) -> Any:
        """Call a function that lists mail, reopening the session if it has expired.

        An expired session is not reported as an error: the answer just lacks the list,
        or describes some other mailbox.
        """
        for _ in range(2):
            data = self._call(function, sid_token=state.data.get("sid"), **params)
            if "list" in data and str(data.get("email")).partition("@")[0] == state.data["name"]:
                break
            self._open_session(state)
        return data

    def _call(self, function: str, **params: Any) -> Any:
        # Sessions are passed explicitly. The cookie would mix up inboxes sharing a client.
        self._http.cookies.clear()
        return self._json(self._request("GET", "/ajax.php", params={"f": function, **params}))


def _parse_list(data: dict[str, Any]) -> list[MessageSummary]:
    return [
        MessageSummary(
            id=str(item["mail_id"]),
            sender=unescape(item["mail_from"]),
            subject=unescape(item["mail_subject"] or ""),
            received_at=_parse_time(item["mail_timestamp"]),
            raw=item,
        )
        for item in data["list"] or []
    ]


def _parse_message(data: dict[str, Any], address: str, load: Callable[[str], bytes]) -> Message:
    # Plain text mail also arrives as HTML, wrapped in <pre>.
    body = data["mail_body"] or ""

    def attachment(item: dict[str, str]) -> Attachment:
        return Attachment(item["f"] or "attachment", item["t"], lambda: load(item["p"]))

    return Message(
        id=str(data["mail_id"]),
        sender=unescape(data["mail_from"]),
        to=(address,),
        subject=unescape(data["mail_subject"] or ""),
        received_at=_parse_time(data["mail_timestamp"]),
        text=html_to_text(body),
        html=body if "html" in data.get("content_type", "") else None,
        attachments=tuple(attachment(item) for item in data.get("att_info") or []),
        raw=data,
    )


def _parse_time(value: str | int) -> datetime | None:
    seconds = int(value)
    return datetime.fromtimestamp(seconds, timezone.utc) if seconds else None
