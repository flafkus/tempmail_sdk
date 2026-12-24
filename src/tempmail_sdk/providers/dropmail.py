"""DropMail: https://dropmail.me/api/"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Any, ClassVar

import httpx

from .._text import html_to_text
from ..client import Provider
from ..errors import (
    AuthError,
    InvalidAddress,
    MessageNotFound,
    ProviderUnavailable,
    RateLimited,
    UnexpectedResponse,
)
from ..inbox import InboxState
from ..models import Attachment, Feature, Message, MessageSummary

_SUMMARY = "id headerFrom fromAddr headerSubject receivedAt"
_FULL = f"{_SUMMARY} toAddr text html attachments {{ name mime downloadUrl }}"


class _SessionGone(UnexpectedResponse):
    pass


class DropMail(Provider):
    """Shows the 100 newest messages of an inbox.

    An inbox's mail is deleted 10 minutes after it was last checked. The address survives that,
    and is brought back the next time the inbox is used.

    Without a ``token``, one that lasts a day is requested when needed and shared by the whole
    process. DropMail wants a captcha after a few such requests, so programs that start often
    should pass their own, free at https://dropmail.me/api/.
    """

    name = "dropmail"
    base_url = "https://dropmail.me/api"
    features = frozenset({Feature.CHOOSE_DOMAIN, Feature.ATTACHMENTS})
    _shared_token: ClassVar[str | None] = None

    def __init__(
        self,
        *,
        token: str | None = None,
        proxy: str | Iterable[str] | None = None,
        timeout: float = 10.0,
        retries: int = 2,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(proxy=proxy, timeout=timeout, retries=retries, transport=transport)
        self._own_token = token
        self._domain_ids: dict[str, str] = {}

    def _domains(self) -> list[str]:
        data = self._query("{ domains { id name availableVia } }")
        self._domain_ids = self._parse(
            lambda body: {
                item["name"]: item["id"] for item in body["domains"] if "API" in item["availableVia"]
            },
            data,
        )
        return list(self._domain_ids)

    def _create(self, name: str, domain: str | None) -> InboxState:
        options: dict[str, Any] = {"withAddress": True}
        if domain is not None:
            options["domainId"] = self._domain_ids[domain]  # create_inbox has just listed them
        state = InboxState("")
        data = self._query(
            "mutation ($input: IntroduceSessionInput) {"
            " introduceSession(input: $input) { id addresses { address restoreKey } } }",
            {"input": options},
            state=state,
            safe=False,
        )

        def parse(body: dict[str, Any]) -> tuple[str, dict[str, str]]:
            session = body["introduceSession"]
            (address,) = session["addresses"]
            return address["address"], {"session": session["id"], "restore_key": address["restoreKey"]}

        state.address, keys = self._parse(parse, data)
        state.data.update(keys)
        return state

    def _list(self, state: InboxState) -> list[MessageSummary]:
        return self._parse(
            lambda mails: [_parse_summary(mail) for mail in mails], self._mails(state, _SUMMARY)
        )

    def _fetch(self, state: InboxState, message_id: str) -> Message:
        def parse(mails: list[dict[str, Any]]) -> Message | None:
            found = (mail for mail in mails if mail["id"] == message_id)
            return next((_parse_message(mail, self._download) for mail in found), None)

        message = self._parse(parse, self._mails(state, _FULL))
        if message is None:
            raise MessageNotFound(f"no message {message_id!r} in {state.address}")
        return message

    def _download(self, url: str) -> bytes:
        response = self._request("GET", url)  # the link works without the token
        if response.status_code == 404:
            raise MessageNotFound(f"attachment {url!r} is gone")
        if not response.is_success:
            raise UnexpectedResponse(f"{self.name} answered with HTTP {response.status_code}")
        return response.content

    def _mails(self, state: InboxState, fields: str) -> Any:
        query = f"query ($id: ID!) {{ session(id: $id) {{ mails {{ {fields} }} }} }}"
        for attempt in range(2):
            if attempt:
                self._revive(state)
            try:
                data = self._query(query, {"id": state.data["session"]}, state=state)
            except _SessionGone:
                continue
            session = self._parse(lambda body: body["session"], data)
            if session is not None:
                return self._parse(lambda found: found["mails"], session)
        raise UnexpectedResponse(f"{self.name} lost the new session for {state.address}")

    def _revive(self, state: InboxState) -> None:
        """Move the address to a new session, its old one having expired."""
        data = self._query(
            "mutation { introduceSession(input: {withAddress: false}) { id } }", state=state, safe=False
        )
        session = self._parse(lambda body: body["introduceSession"]["id"], data)
        restore = {
            "sessionId": session,
            "mailAddress": state.address,
            "restoreKey": state.data["restore_key"],
        }
        data = self._query(
            "mutation ($input: RestoreAddressInput!) { restoreAddress(input: $input) { address } }",
            {"input": restore},
            state=state,
            safe=False,
        )
        self._parse(lambda body: body["restoreAddress"]["address"], data)
        state.data["session"] = session

    def _query(
        self,
        query: str,
        variables: dict[str, Any] | None = None,
        *,
        state: InboxState | None = None,
        safe: bool = True,
    ) -> Any:
        """Run a GraphQL query, with the inbox's own token if there is one, replacing it if it expired."""
        token = state.data.get("token") if state else None
        for attempt in range(2):
            if attempt or token is None:
                token = self._replace_token(token)
            response = self._request(
                "POST",
                "/graphql/-",
                safe=safe,
                headers={"Authorization": f"Bearer {token}"},
                json={"query": query, "variables": variables or {}},
            )
            if response.status_code != 401:
                break
        else:
            raise AuthError(f"{self.name} rejected the token")
        if state:
            state.data["token"] = token

        body = self._json(response)
        problem = self._parse(_parse_error, body)
        if problem is None:
            return self._parse(lambda item: item["data"], body)
        code, message = problem
        if code == "SESSION_NOT_FOUND":
            raise _SessionGone(f"{self.name} session has expired")
        if code == "RATE_LIMIT_EXCEEDED":
            raise RateLimited(f"{self.name} rate limit reached")
        if code == "DOMAIN_NOT_FOUND":
            raise InvalidAddress(f"{self.name} no longer offers this domain")
        if message == "already_in_use":
            raise ProviderUnavailable(
                f"{self.name} still has the address in another session; try again later"
            )
        raise UnexpectedResponse(f"{self.name} reported an error: {message}")

    def _replace_token(self, rejected: str | None) -> str:
        known = self._own_token or DropMail._shared_token
        if known is not None and known != rejected:
            return known
        if self._own_token is not None:
            raise AuthError(f"{self.name} rejected the token")
        # The API has no call for this, but it is what the button on its page does.
        response = self._request("POST", "/token/generate", json={"type": "af", "lifetime": "1d"})
        if response.status_code == 402:
            raise ProviderUnavailable(
                f"{self.name} wants a captcha before it gives out another token; "
                "get one at https://dropmail.me/api/ and pass DropMail(token=...)"
            )
        token = self._parse(lambda body: str(body["token"]), self._json(response))
        DropMail._shared_token = token
        return token


def _parse_error(body: dict[str, Any]) -> tuple[str | None, str] | None:
    errors = body.get("errors")
    if not errors:
        return None
    return (errors[0].get("extensions") or {}).get("code"), str(errors[0].get("message"))


def _parse_summary(data: dict[str, Any]) -> MessageSummary:
    return MessageSummary(
        id=data["id"],
        sender=data["headerFrom"] or data["fromAddr"],
        subject=data["headerSubject"] or "",
        received_at=_parse_time(data["receivedAt"]),
        raw=data,
    )


def _parse_message(data: dict[str, Any], download: Callable[[str], bytes]) -> Message:
    html = data["html"] or None

    def attachment(item: dict[str, Any]) -> Attachment:
        url = item["downloadUrl"]
        return Attachment(item["name"] or "attachment", item["mime"], lambda: download(url))

    return Message(
        id=data["id"],
        sender=data["headerFrom"] or data["fromAddr"],
        to=(data["toAddr"],),
        subject=data["headerSubject"] or "",
        received_at=_parse_time(data["receivedAt"]),
        text=(data["text"] or "").strip() or html_to_text(html or ""),
        html=html,
        attachments=tuple(attachment(item) for item in data["attachments"] or []),
        raw=data,
    )


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))
