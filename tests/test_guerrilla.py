from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest

from tempmail_sdk import GuerrillaMail, MessageNotFound, UnexpectedResponse

WELCOME = {
    "mail_id": 1,
    "mail_from": "no-reply@guerrillamail.com",
    "mail_subject": "Welcome to Guerrilla Mail",
    "mail_timestamp": 0,
}


def mail(number: int) -> dict:
    return {
        "mail_id": str(number),
        "mail_from": "shop@example.com",
        "mail_subject": "Payments &amp; billing",
        "mail_timestamp": "1797904005",
    }


class Server:
    """Behaves like the real API did in December 2026."""

    def __init__(self) -> None:
        self.sessions: dict[str, str] = {}
        self.mail: list[dict] = [WELCOME]
        self.body = {"content_type": "text/html", "mail_body": "<p>Hi</p>"}
        self.deleted: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert "cookie" not in request.headers
        query = request.url.params
        user = self.sessions.get(query.get("sid_token", ""))
        if request.url.host == "www.guerrillamail.com":
            if not user or query["part_id"] != "1.2":
                return httpx.Response(200, html="<html>")
            disposition = {"Content-Disposition": 'attachment; filename="note.bin"'}
            return httpx.Response(200, content=b"\x00file", headers=disposition)
        answer: object
        if query["f"] == "set_email_user":
            sid = f"sid{len(self.sessions)}"
            self.sessions[sid] = query["email_user"]
            address = f"{query['email_user']}@guerrillamailblock.com"
            answer = {"email_addr": address, "sid_token": sid}
        elif query["f"] == "get_email_list":
            offset = int(query["offset"])
            answer = {"stats": {}}
            if user:
                page = self.mail[offset : offset + 20]
                answer = {"list": page, "email": f"{user}@guerrillamailblock.com"}
        elif query["f"] == "fetch_email":
            found = [item for item in self.mail if str(item["mail_id"]) == query["email_id"]]
            answer = {**found[0], **self.body} if user and found else False
        else:
            assert query["f"] == "del_email" and user
            self.deleted.append(query["email_ids[]"])
            answer = {"deleted_ids": self.deleted}
        return httpx.Response(200, json=answer, headers={"Set-Cookie": "PHPSESSID=x"})


@pytest.fixture
def server():
    return Server()


@pytest.fixture
def provider(server):
    with GuerrillaMail(transport=httpx.MockTransport(server)) as provider:
        yield provider


def test_create(provider):
    assert provider.create_inbox("kacper").address == "kacper@guerrillamailblock.com"
    assert provider.create_inbox("kacper", domain="grr.la").address == "kacper@grr.la"


def test_list_hides_the_welcome_message(provider, server):
    inbox = provider.create_inbox()
    assert inbox.messages() == []
    server.mail = [mail(7), WELCOME]
    (summary,) = inbox.messages()
    assert (summary.id, summary.sender, summary.subject) == ("7", "shop@example.com", "Payments & billing")
    assert summary.received_at == datetime(2026, 12, 22, 1, 46, 45, tzinfo=timezone.utc)


def test_list_reads_every_page(provider, server):
    server.mail = [mail(number) for number in range(70, 25, -1)]
    assert len(provider.create_inbox().messages()) == 45


def test_fetch_html(provider, server):
    server.mail = [mail(7)]
    message = provider.create_inbox("me").get("7")
    assert (message.text, message.html) == ("Hi", "<p>Hi</p>")
    assert message.to == ("me@guerrillamailblock.com",)


def test_fetch_plain_text_is_unwrapped(provider, server):
    server.mail = [mail(7)]
    server.body = {"content_type": "text", "mail_body": "<pre>Tips &amp; notes\r\nTwo</pre>"}
    message = provider.create_inbox().get("7")
    assert message.html is None
    assert message.text.split() == ["Tips", "&", "notes", "Two"]


def test_attachments(provider, server):
    server.mail = [mail(7)]
    server.body["att_info"] = [
        {"t": "application/pdf", "f": "note.bin", "p": "1.2"},
        {"t": "text/plain", "f": "gone.txt", "p": "1.3"},
    ]
    good, gone = provider.create_inbox("me").get("7").attachments
    assert (good.filename, good.content_type) == ("note.bin", "application/pdf")
    server.sessions.clear()  # reading later must survive an expired session
    assert good.read() == b"\x00file"
    with pytest.raises(MessageNotFound):
        gone.read()


def test_missing_message(provider):
    with pytest.raises(MessageNotFound):
        provider.create_inbox().get("404")


@pytest.mark.parametrize("action", ["list", "fetch", "delete"])
def test_expired_session_is_reopened(provider, server, action):
    server.mail = [mail(7)]
    inbox = provider.create_inbox("me")
    server.sessions.clear()
    if action == "list":
        assert len(inbox.messages()) == 1
    elif action == "fetch":
        assert inbox.get("7").id == "7"
    else:
        inbox.delete_message("7")
        assert server.deleted == ["7"]
    assert list(server.sessions.values()) == ["me"]


def test_session_for_another_mailbox_is_not_trusted(provider, server):
    inbox = provider.create_inbox("me")
    server.sessions["sid0"] = "someone-else"
    inbox.messages()
    assert server.sessions[inbox.to_dict()["data"]["sid"]] == "me"


def test_changed_format():
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"new": "format"}))
    with pytest.raises(UnexpectedResponse):
        GuerrillaMail(transport=transport).create_inbox()
