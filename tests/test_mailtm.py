"""mail.tm offered no domains when this was written, so these follow its OpenAPI schema."""

from __future__ import annotations

import json

import httpx
import pytest

from tempmail_sdk import (
    AddressTaken,
    AuthError,
    DuckMail,
    InvalidAddress,
    MailGW,
    MailTM,
    MessageNotFound,
    NoDomainsAvailable,
    WaitTimeout,
)

MESSAGE = {
    "id": "m1",
    "from": {"name": "Shop", "address": "shop@example.com"},
    "to": [{"name": "", "address": "me@one.test"}],
    "subject": "Verify",
    "createdAt": "2026-12-22T01:31:46+00:00",
}
FULL = {
    **MESSAGE,
    "text": "",
    "html": ["<p>Hi</p>", "<p>there</p>"],
    "attachments": [
        {"id": "ATT1", "filename": "a.txt", "contentType": "text/plain"},
        {"id": "ATT2", "filename": "b.txt", "contentType": "text/plain"},
    ],
}


class Server:
    def __init__(self) -> None:
        self.domains = [
            {"domain": "one.test", "isActive": True, "isPrivate": False},
            {"domain": "off.test", "isActive": False, "isPrivate": False},
            {"domain": "own.test", "isActive": True, "isPrivate": True},
        ]
        self.passwords: dict[str, str] = {}
        self.token = 0
        self.rejection: str | None = None
        self.calls: list[str] = []
        self.pages = 1

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(f"{request.method} {path}")
        body = json.loads(request.content) if request.content else {}
        if path == "/domains":
            return httpx.Response(200, json={"hydra:member": self.domains})
        if path == "/accounts":
            if self.rejection:
                return httpx.Response(422, json={"hydra:description": self.rejection})
            self.passwords[body["address"]] = body["password"]
            return httpx.Response(201, json={"id": "acc"})
        if path == "/token":
            if self.passwords.get(body["address"]) != body["password"]:
                return httpx.Response(401, json={"code": 401, "message": "Invalid credentials."})
            self.token += 1
            return httpx.Response(200, json={"token": f"t{self.token}"})

        if request.headers.get("Authorization") != f"Bearer t{self.token}":
            return httpx.Response(401, json={"code": 401})
        if path == "/messages":
            page = int(request.url.params["page"])
            view = {"hydra:next": "/messages?page=2"} if page < self.pages else {}
            member = [{**MESSAGE, "id": f"m{page}"}]
            return httpx.Response(200, json={"hydra:member": member, "hydra:view": view})
        if path == "/me":
            return httpx.Response(200, json={"id": "acc"})
        if path in ("/messages/m1", "/accounts/acc"):
            return httpx.Response(204) if request.method == "DELETE" else httpx.Response(200, json=FULL)
        if path.startswith("/messages/m1/attachment/"):
            return httpx.Response(200, content=path.rpartition("/")[2].encode())
        return httpx.Response(404, json={})


@pytest.fixture
def server():
    return Server()


@pytest.fixture
def provider(server):
    with MailTM(transport=httpx.MockTransport(server)) as provider:
        yield provider


def test_domains_leaves_out_unusable_ones(provider):
    assert provider.domains() == ["one.test"]


def test_no_domains(provider, server, clock):
    server.domains = []
    with pytest.raises(NoDomainsAvailable):
        provider.create_inbox()


def test_create_and_read(provider):
    inbox = provider.create_inbox("me")
    assert inbox.address == "me@one.test"
    assert not inbox.is_public
    (summary,) = inbox.messages()
    assert summary.sender == "Shop <shop@example.com>"
    message = inbox.get(summary)
    assert message.text == "Hi\n\nthere"
    assert message.to == ("me@one.test",)
    assert [attachment.read() for attachment in message.attachments] == [b"ATT1", b"ATT2"]


@pytest.mark.parametrize(
    ("reason", "error"),
    [("address: This value is already used", AddressTaken), ("address: not valid", InvalidAddress)],
)
def test_rejected_address(provider, server, reason, error):
    server.rejection = reason
    with pytest.raises(error) as caught:
        provider.create_inbox("me")
    assert type(caught.value) is error


def test_reads_every_page(provider, server):
    server.pages = 2
    assert [summary.id for summary in provider.create_inbox().messages()] == ["m1", "m2"]


def test_expired_token_is_renewed(provider, server):
    inbox = provider.create_inbox()
    server.token += 1
    assert len(inbox.messages()) == 1


def test_changed_password_is_an_auth_error(provider, server):
    inbox = provider.create_inbox()
    server.token += 1
    server.passwords.clear()
    with pytest.raises(AuthError):
        inbox.messages()


def test_login_then_delete_looks_up_the_account(provider, server):
    server.passwords["old@one.test"] = "pw"
    provider.login("old@one.test", "pw").delete()
    assert server.calls[-2:] == ["GET /me", "DELETE /accounts/acc"]
    with pytest.raises(AuthError):
        provider.login("old@one.test", "wrong")


def test_messages_can_be_deleted_or_missing(provider, server):
    inbox = provider.create_inbox()
    inbox.delete_message("m1")
    assert server.calls[-1] == "DELETE /messages/m1"
    for action in (inbox.get, inbox.delete_message):
        with pytest.raises(MessageNotFound):
            action("gone")


def test_restore(provider):
    inbox = provider.create_inbox("me")
    restored = provider.restore(inbox.to_dict())
    assert restored.wait_for_message().id == "m1"


def test_wait_timeout(provider, clock):
    inbox = provider.create_inbox()
    with pytest.raises(WaitTimeout):
        inbox.wait_for_message(subject="something else", timeout=10)


def test_mailgw_only_differs_in_address(server):
    provider = MailGW(transport=httpx.MockTransport(server))
    assert provider.create_inbox().to_dict()["provider"] == "mailgw"
    assert provider._http.base_url.host == "api.mail.gw"


class DuckServer(Server):
    """Follows DuckMail's documentation where it differs from mail.tm's."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/accounts" and self.rejection:
            status = 422 if "exists" in self.rejection else 400
            return httpx.Response(status, json={"error": "Bad Request", "message": self.rejection})
        if path == "/messages/m1" and request.method == "GET":
            attachment = {"id": "0", "filename": "a b.pdf", "contentType": "application/pdf"}
            attachment["downloadUrl"] = "/serve/mailbox/x/attach/0/a b.pdf"
            return httpx.Response(200, json={**FULL, "attachments": [attachment]})
        if path == "/serve/mailbox/x/attach/0/a b.pdf":
            assert request.headers["Authorization"] == f"Bearer t{self.token}"
            return httpx.Response(200, content=b"\x00file")
        return super().__call__(request)


@pytest.fixture
def duck_server():
    return DuckServer()


@pytest.fixture
def duck(duck_server):
    with DuckMail(transport=httpx.MockTransport(duck_server)) as provider:
        yield provider


def test_duckmail_domains_have_no_status(duck, duck_server):
    duck_server.domains = [{"domain": "duck.test", "isVerified": True}]
    assert duck.domains() == ["duck.test"]


def test_duckmail_attachments_use_their_own_link(duck):
    inbox = duck.create_inbox("me")
    assert inbox.to_dict()["provider"] == "duckmail"
    (attachment,) = inbox.get("m1").attachments
    assert (attachment.filename, attachment.read()) == ("a b.pdf", b"\x00file")


@pytest.mark.parametrize(
    ("reason", "error"),
    [("Email address already exists", AddressTaken), ("Invalid email address", InvalidAddress)],
)
def test_duckmail_rejected_address(duck, duck_server, reason, error):
    duck_server.rejection = reason
    with pytest.raises(error, match=reason) as caught:
        duck.create_inbox("me")
    assert type(caught.value) is error
