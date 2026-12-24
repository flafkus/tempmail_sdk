"""mail.tm (https://docs.mail.tm), mail.gw (the same software) and DuckMail (a copy of its API)."""

from __future__ import annotations

import secrets
from collections.abc import Callable
from datetime import datetime
from typing import Any
from urllib.parse import quote

import httpx

from .._text import html_to_text
from ..client import Provider
from ..errors import (
    AddressTaken,
    AuthError,
    InvalidAddress,
    MessageNotFound,
    NoDomainsAvailable,
    UnexpectedResponse,
)
from ..inbox import Inbox, InboxState
from ..models import Attachment, Feature, Message, MessageSummary


class MailTM(Provider):
    """Creates a real account per inbox, so only the password holder can read it."""

    name = "mailtm"
    base_url = "https://api.mail.tm"
    features = frozenset(
        {
            Feature.CUSTOM_NAME,
            Feature.CHOOSE_DOMAIN,
            Feature.DELETE_MESSAGE,
            Feature.DELETE_INBOX,
            Feature.ATTACHMENTS,
        }
    )

    def login(self, address: str, password: str) -> Inbox:
        """Open an existing account."""
        state = InboxState(address, {"password": password})
        self._log_in(state)
        return Inbox(self, state)

    def _domains(self) -> list[str]:
        items = self._collection(lambda url: self._request("GET", url), "/domains")
        return self._parse(
            lambda found: [
                item["domain"]
                for item in found
                if item.get("isActive", True) and not item.get("isPrivate", False)
            ],
            items,
        )

    def _create(self, name: str, domain: str | None) -> InboxState:
        if domain is None:
            available = self._domains()
            if not available:
                raise NoDomainsAvailable(f"{self.name} currently offers no domains")
            domain = secrets.choice(available)
        state = InboxState(f"{name}@{domain}", {"password": secrets.token_urlsafe(18)})
        response = self._request(
            "POST", "/accounts", json={"address": state.address, "password": state.data["password"]}
        )
        if response.status_code in (400, 422):
            detail = _error_detail(response)
            error = AddressTaken if "already" in detail else InvalidAddress
            raise error(f"{self.name} rejected {state.address}: {detail}")
        self._json(response)
        self._log_in(state)
        return state

    def _list(self, state: InboxState) -> list[MessageSummary]:
        items = self._collection(lambda url: self._authed("GET", state, url), "/messages")
        return self._parse(lambda found: [_parse_summary(item) for item in found], items)

    def _fetch(self, state: InboxState, message_id: str) -> Message:
        response = self._message_request("GET", state, message_id)

        def attachment(item: dict[str, Any]) -> Attachment:
            path = self._attachment_path(message_id, item)
            return Attachment(item["filename"], item["contentType"], lambda: self._download(state, path))

        return self._parse(lambda data: _parse_message(data, attachment), self._json(response))

    def _attachment_path(self, message_id: str, item: dict[str, Any]) -> str:
        return f"/messages/{quote(message_id, safe='')}/attachment/{quote(item['id'], safe='')}"

    def _download(self, state: InboxState, path: str) -> bytes:
        response = self._authed("GET", state, path)
        if response.status_code == 404:
            raise MessageNotFound(f"attachment {path!r} is gone")
        self._check(response)
        return response.content

    def _delete_message(self, state: InboxState, message_id: str) -> None:
        self._check(self._message_request("DELETE", state, message_id))

    def _delete_inbox(self, state: InboxState) -> None:
        if "id" not in state.data:
            me = self._json(self._authed("GET", state, "/me"))
            state.data["id"] = self._parse(lambda data: data["id"], me)
        self._check(self._authed("DELETE", state, f"/accounts/{quote(state.data['id'], safe='')}"))

    def _log_in(self, state: InboxState) -> None:
        response = self._request(
            "POST",
            "/token",
            safe=True,
            json={"address": state.address, "password": state.data["password"]},
        )
        if response.status_code == 401:
            raise AuthError(f"{self.name} rejected the login for {state.address}")
        data = self._json(response)
        state.data["token"] = self._parse(lambda item: item["token"], data)
        if "id" in data:
            state.data["id"] = data["id"]

    def _authed(self, method: str, state: InboxState, url: str) -> httpx.Response:
        """Send a request as the account, logging in again if the token has expired."""
        for attempt in range(2):
            if attempt or "token" not in state.data:
                self._log_in(state)
            headers = {"Authorization": f"Bearer {state.data['token']}"}
            response = self._request(method, url, headers=headers)
            if response.status_code != 401:
                return response
        raise AuthError(f"{self.name} no longer accepts the login for {state.address}")

    def _message_request(self, method: str, state: InboxState, message_id: str) -> httpx.Response:
        response = self._authed(method, state, f"/messages/{quote(message_id, safe='')}")
        if response.status_code == 404:
            raise MessageNotFound(f"no message {message_id!r} in {state.address}")
        return response

    def _check(self, response: httpx.Response) -> None:
        if not response.is_success:
            raise UnexpectedResponse(f"{self.name} answered with HTTP {response.status_code}")

    def _collection(self, get: Callable[[str], httpx.Response], path: str) -> list[Any]:
        """Read every page of a listing."""
        items: list[Any] = []
        page = 1
        while True:
            data = self._json(get(f"{path}?page={page}"))
            items += self._parse(lambda body: body["hydra:member"], data)
            if "hydra:next" not in (data.get("hydra:view") or {}):
                return items
            page += 1


class MailGW(MailTM):
    name = "mailgw"
    base_url = "https://api.mail.gw"


class DuckMail(MailTM):
    """Deletes an inbox after a day. Docs: https://www.duckmail.sbs/llm-api-docs.txt"""

    name = "duckmail"
    base_url = "https://api.duckmail.sbs"

    def _attachment_path(self, message_id: str, item: dict[str, Any]) -> str:
        return str(item["downloadUrl"])


def _error_detail(response: httpx.Response) -> str:
    try:
        data = response.json()
        detail = data["hydra:description"] if "hydra:description" in data else data["message"]
    except (KeyError, TypeError, ValueError):
        return "no reason given"
    return str(detail).replace("\n", "; ")


def _parse_summary(data: dict[str, Any]) -> MessageSummary:
    return MessageSummary(
        id=data["id"],
        sender=_parse_sender(data["from"]),
        subject=data["subject"] or "",
        received_at=_parse_time(data["createdAt"]),
        raw=data,
    )


def _parse_message(data: dict[str, Any], attachment: Callable[[dict[str, Any]], Attachment]) -> Message:
    html = "\n".join(data.get("html") or []) or None
    return Message(
        id=data["id"],
        sender=_parse_sender(data["from"]),
        to=tuple(recipient["address"] for recipient in data["to"]),
        subject=data["subject"] or "",
        received_at=_parse_time(data["createdAt"]),
        text=(data.get("text") or "").strip() or html_to_text(html or ""),
        html=html,
        attachments=tuple(attachment(item) for item in data.get("attachments") or []),
        raw=data,
    )


def _parse_sender(data: dict[str, Any]) -> str:
    name, address = data.get("name"), data["address"]
    return f"{name} <{address}>" if name else str(address)


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))
