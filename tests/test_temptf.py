from __future__ import annotations

import json

import httpx
import pytest

from tempmail_sdk import (
    InvalidAddress,
    MessageNotFound,
    NoDomainsAvailable,
    TempTF,
    UnexpectedResponse,
    UnsupportedFeature,
)

ADDRESS = "someone+x7k2@gmail.com"
HTML_MAIL = {
    "id": "19b47c",
    "from": "shop@example.com",
    "subject": "Verify",
    "date": "2026-12-22T20:08:51.000Z",
    "body": '<p>Your code is 482913</p><a href="https://example.com/go">go</a>',
    "bodyContentType": "html",
    "attachments": [{"id": "ANGj/+=", "name": "a.pdf", "contentType": "application/pdf", "size": 5}],
}
TEXT_MAIL = {**HTML_MAIL, "id": "19b47b", "body": "Hello\r\n", "bodyContentType": "text", "attachments": []}


class Server:
    """Behaves like the real API did in December 2026."""

    def __init__(self) -> None:
        self.address: str | None = ADDRESS
        self.mail: object = [HTML_MAIL, TEXT_MAIL]
        self.attachment = httpx.Response(200, content=b"\x00file")
        self.seen: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if request.url.path == "/api/account":
            return httpx.Response(200, json={"email": self.address})
        if request.url.path == "/api/check":
            assert json.loads(request.content) == {"email": ADDRESS}
            return httpx.Response(200, json={"data": self.mail, "totalReceived": 1000})
        assert request.url.path == "/api/attachment"
        return self.attachment


@pytest.fixture
def server():
    return Server()


@pytest.fixture
def provider(server):
    return TempTF(transport=httpx.MockTransport(server))


def test_create(provider, server):
    assert provider.create_inbox().address == ADDRESS
    assert dict(server.seen[0].url.params) == {"plus": "1"}


def test_create_with_a_domain(provider, server):
    provider.create_inbox(domain="Gmail.com")
    assert dict(server.seen[0].url.params) == {"plus": "1", "providers": "gmail"}
    with pytest.raises(InvalidAddress, match=r"outlook\.com"):
        provider.create_inbox(domain="example.com")


def test_names_cannot_be_chosen(provider):
    with pytest.raises(UnsupportedFeature):
        provider.create_inbox("me")


def test_no_addresses_left(provider, server):
    server.address = None
    with pytest.raises(NoDomainsAvailable, match=r"hotmail\.com"):
        provider.create_inbox(domain="hotmail.com")


def test_list(provider):
    first, second = provider.create_inbox().messages()
    assert (first.id, first.sender, first.subject) == ("19b47c", "shop@example.com", "Verify")
    assert first.received_at.isoformat() == "2026-12-22T20:08:51+00:00"
    assert second.id == "19b47b"


def test_fetch_html(provider, server):
    message = provider.create_inbox().get("19b47c")
    assert message.html == HTML_MAIL["body"]
    assert message.codes == ["482913"]
    assert message.links == ["https://example.com/go"]
    assert message.to == (ADDRESS,)
    (attachment,) = message.attachments
    assert (attachment.filename, attachment.content_type) == ("a.pdf", "application/pdf")
    assert attachment.read() == b"\x00file"
    # The plus sign must be escaped, or the service would read it as a space.
    assert b"email=someone%2Bx7k2%40gmail.com" in server.seen[-1].url.query
    assert dict(server.seen[-1].url.params) == {
        "email": ADDRESS,
        "messageId": "19b47c",
        "attachmentId": "ANGj/+=",
    }


def test_fetch_text(provider):
    message = provider.create_inbox().get("19b47b")
    assert (message.text, message.html, message.attachments) == ("Hello", None, ())


def test_missing_message(provider):
    with pytest.raises(MessageNotFound):
        provider.create_inbox().get("nope")


@pytest.mark.parametrize(("status", "error"), [(404, MessageNotFound), (400, UnexpectedResponse)])
def test_attachment_errors(provider, server, status, error):
    server.attachment = httpx.Response(status, json={"error": "Not found"})
    (attachment,) = provider.create_inbox().get("19b47c").attachments
    with pytest.raises(error):
        attachment.read()


@pytest.mark.parametrize("mail", [None, [{"id": "1"}]])
def test_unknown_format(provider, server, mail):
    server.mail = mail
    with pytest.raises(UnexpectedResponse):
        provider.create_inbox().messages()
