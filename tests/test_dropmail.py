"""These follow DropMail's documentation and GraphQL schema."""

from __future__ import annotations

import json

import httpx
import pytest

from tempmail_sdk import (
    AuthError,
    DropMail,
    InvalidAddress,
    MessageNotFound,
    ProviderUnavailable,
    RateLimited,
    UnexpectedResponse,
    UnsupportedFeature,
)

ADDRESS = "abc@dropmail.me"
MAIL = {
    "id": "TWFpbDox",
    "headerFrom": "Shop <shop@example.com>",
    "fromAddr": "bounce@example.com",
    "headerSubject": "Verify",
    "receivedAt": "2026-12-23T10:00:00.123+00:00",
    "toAddr": ADDRESS,
    "text": "Your code is 482913\r\n",
    "html": "<p>Your code is 482913</p>",
    "attachments": [
        {"name": "a.pdf", "mime": "application/pdf", "downloadUrl": "https://dropmail.me/download/a"},
        {"name": None, "mime": "text/plain", "downloadUrl": "https://dropmail.me/download/gone"},
    ],
}
UNREADABLE = {
    **MAIL,
    "id": "TWFpbDow",
    "headerFrom": None,
    "headerSubject": None,
    "text": None,
    "html": None,
    "attachments": None,
}


class ForgetfulSet(set):
    def add(self, item):
        pass


class Server:
    def __init__(self) -> None:
        self.tokens: list[str] = []
        self.valid: set[str] = set()
        self.token_status = 200
        self.sessions: dict[str, list[str]] = {}
        self.started = 0
        self.error: str | None = None
        self.calls: list[str] = []
        self.inputs: list[dict[str, object]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith("/download/"):
            assert "Authorization" not in request.headers
            return httpx.Response(200, content=b"\x00file") if path.endswith("/a") else httpx.Response(404)
        body = json.loads(request.content)
        if path == "/api/token/generate":
            assert body == {"type": "af", "lifetime": "1d"}
            if self.token_status != 200:
                return httpx.Response(self.token_status, json={"captcha": {}})
            self.tokens.append(f"af_{len(self.tokens) + 1}")
            self.valid.add(self.tokens[-1])
            return httpx.Response(200, json={"token": self.tokens[-1]})

        assert path == "/api/graphql/-"
        if request.headers["Authorization"].removeprefix("Bearer ") not in self.valid:
            error = {"message": "token_expired", "extensions": {"code": "authentication_error"}}
            return httpx.Response(401, json={"errors": [error]})
        if self.error:
            return self.fail(self.error)
        return self.run(body["query"], body["variables"])

    def fail(self, code: str) -> httpx.Response:
        error = {"message": "went wrong", "extensions": {"code": code}}
        return httpx.Response(200, json={"data": {"session": None}, "errors": [error]})

    def run(self, query: str, variables: dict[str, dict[str, object]]) -> httpx.Response:
        if "domains" in query:
            self.calls.append("domains")
            domains = [
                {"id": "D1", "name": "dropmail.me", "availableVia": ["API", "WEB"]},
                {"id": "D2", "name": "web.test", "availableVia": ["WEB"]},
            ]
            return httpx.Response(200, json={"data": {"domains": domains}})
        if "introduceSession" in query:
            self.calls.append("introduceSession")
            self.started += 1
            session = f"S{self.started}"
            self.sessions[session] = []
            result: dict[str, object] = {"id": session}
            if variables:
                self.inputs.append(variables["input"])
                self.sessions[session].append(ADDRESS)
                result["addresses"] = [{"address": ADDRESS, "restoreKey": "key"}]
            return httpx.Response(200, json={"data": {"introduceSession": result}})
        if "restoreAddress" in query:
            self.calls.append("restoreAddress")
            wanted = variables["input"]
            assert (wanted["mailAddress"], wanted["restoreKey"]) == (ADDRESS, "key")
            self.sessions[str(wanted["sessionId"])].append(ADDRESS)
            return httpx.Response(200, json={"data": {"restoreAddress": {"address": ADDRESS}}})
        self.calls.append("session")
        if ADDRESS not in self.sessions.get(str(variables["id"]), []):
            return self.fail("SESSION_NOT_FOUND")
        return httpx.Response(200, json={"data": {"session": {"mails": [MAIL, UNREADABLE]}}})


@pytest.fixture(autouse=True)
def no_shared_token(monkeypatch):
    monkeypatch.setattr(DropMail, "_shared_token", None)


@pytest.fixture
def server():
    return Server()


@pytest.fixture
def provider(server):
    with DropMail(transport=httpx.MockTransport(server)) as provider:
        yield provider


def test_create(provider, server):
    inbox = provider.create_inbox()
    assert inbox.address == ADDRESS
    assert not inbox.is_public
    assert server.inputs == [{"withAddress": True}]
    provider.create_inbox()
    assert server.tokens == ["af_1"]


def test_create_with_a_domain(provider, server):
    assert provider.domains() == ["dropmail.me"]
    provider.create_inbox(domain="Dropmail.me")
    assert server.inputs == [{"withAddress": True, "domainId": "D1"}]
    with pytest.raises(InvalidAddress):
        provider.create_inbox(domain="web.test")


def test_names_cannot_be_chosen(provider):
    with pytest.raises(UnsupportedFeature):
        provider.create_inbox("me")


def test_list(provider):
    first, second = provider.create_inbox().messages()
    assert (first.id, first.sender, first.subject) == ("TWFpbDox", "Shop <shop@example.com>", "Verify")
    assert first.received_at.isoformat() == "2026-12-23T10:00:00.123000+00:00"
    assert (second.sender, second.subject) == ("bounce@example.com", "")


def test_fetch(provider):
    inbox = provider.create_inbox()
    message = inbox.get("TWFpbDox")
    assert (message.text, message.html, message.to) == ("Your code is 482913", MAIL["html"], (ADDRESS,))
    first, second = message.attachments
    assert (first.filename, first.content_type, first.read()) == ("a.pdf", "application/pdf", b"\x00file")
    assert second.filename == "attachment"
    with pytest.raises(MessageNotFound):
        second.read()

    unreadable = inbox.get("TWFpbDow")
    assert (unreadable.text, unreadable.html, unreadable.attachments) == ("", None, ())
    with pytest.raises(MessageNotFound):
        inbox.get("nope")


def test_expired_session_is_replaced(provider, server):
    inbox = provider.create_inbox()
    server.sessions.clear()
    server.calls.clear()
    assert len(inbox.messages()) == 2
    assert server.calls == ["session", "introduceSession", "restoreAddress", "session"]
    server.calls.clear()
    inbox.messages()
    assert server.calls == ["session"]


def test_one_token_serves_every_provider(server):
    for _ in range(3):
        DropMail(transport=httpx.MockTransport(server)).create_inbox()
    assert server.tokens == ["af_1"]


def test_restore_uses_the_saved_token(server, monkeypatch):
    transport = httpx.MockTransport(server)
    saved = DropMail(transport=transport).create_inbox().to_dict()
    monkeypatch.setattr(DropMail, "_shared_token", None)
    restored = DropMail(transport=transport).restore(json.loads(json.dumps(saved)))
    assert restored.wait_for_message().id == "TWFpbDow"
    assert server.tokens == ["af_1"]


def test_expired_token_is_replaced(provider, server):
    first, second = provider.create_inbox(), provider.create_inbox()
    server.valid.clear()
    assert len(first.messages()) == len(second.messages()) == 2
    assert server.tokens == ["af_1", "af_2"]
    assert first.to_dict()["data"]["token"] == "af_2"


def test_own_token(server):
    server.valid.add("af_own")
    provider = DropMail(token="af_own", transport=httpx.MockTransport(server))
    inbox = provider.create_inbox()
    server.valid.clear()
    with pytest.raises(AuthError):
        inbox.messages()
    assert server.tokens == []


def test_new_token_that_does_not_work(provider, server, monkeypatch):
    monkeypatch.setattr(server, "valid", ForgetfulSet())
    with pytest.raises(AuthError):
        provider.create_inbox()


def test_captcha(provider, server):
    server.token_status = 402
    with pytest.raises(ProviderUnavailable, match="captcha"):
        provider.create_inbox()


@pytest.mark.parametrize(
    ("code", "error"),
    [
        ("RATE_LIMIT_EXCEEDED", RateLimited),
        ("DOMAIN_NOT_FOUND", InvalidAddress),
        ("resolver_error", UnexpectedResponse),
    ],
)
def test_errors(provider, server, code, error):
    server.error = code
    with pytest.raises(error):
        provider.create_inbox()


def test_address_still_in_another_session(provider, server, monkeypatch):
    inbox = provider.create_inbox()
    error = {"message": "already_in_use", "extensions": {"code": "resolver_error"}}
    monkeypatch.setattr(server, "run", lambda *_: httpx.Response(200, json={"errors": [error]}))
    with pytest.raises(ProviderUnavailable, match="another session"):
        inbox.messages()


def test_session_that_cannot_be_replaced(provider, server):
    inbox = provider.create_inbox()
    server.error = "SESSION_NOT_FOUND"
    with pytest.raises(UnexpectedResponse):
        inbox.messages()
