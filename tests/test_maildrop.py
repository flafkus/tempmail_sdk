from __future__ import annotations

import json
from email.message import EmailMessage

import httpx
import pytest

from tempmail_sdk import Maildrop, MessageNotFound, UnexpectedResponse, UnsupportedFeature

SUMMARY = {
    "id": "abc",
    "headerfrom": "Shop <no-reply@example.com>",
    "subject": "Report",
    "date": "2026-12-22T01:31:46.892Z",
}


def provider_with(data=None, **body):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=body or {"data": data})

    return Maildrop(transport=httpx.MockTransport(handler)), seen


def fetch(source: str, html: str | None = None):
    message = {**SUMMARY, "rcptto": ["me@maildrop.cc"], "data": source, "html": html}
    provider, _ = provider_with({"message": message})
    return provider.create_inbox("me").get("abc")


def test_create_needs_no_request():
    provider, seen = provider_with()
    assert provider.create_inbox("me").address == "me@maildrop.cc"
    assert seen == []
    with pytest.raises(UnsupportedFeature):
        provider.create_inbox(domain="maildrop.cc")


def test_list():
    provider, seen = provider_with({"inbox": [SUMMARY]})
    (summary,) = provider.create_inbox("me").messages()
    assert (summary.id, summary.sender) == ("abc", "Shop <no-reply@example.com>")
    assert summary.received_at.isoformat() == "2026-12-22T01:31:46.892000+00:00"
    assert seen[0]["variables"] == {"mailbox": "me"}


def test_fetch_multipart_with_attachment():
    mail = EmailMessage()
    mail.set_content("Your code is 482913 é ok")
    mail.add_alternative('<a href="https://example.com/go">go</a>', subtype="html")
    mail.add_attachment(b"\x00\x01", maintype="application", subtype="pdf", filename="a.pdf")
    message = fetch(mail.as_string())
    assert message.text == "Your code is 482913 é ok"
    assert message.codes == ["482913"]
    assert message.links == ["https://example.com/go"]
    assert message.to == ("me@maildrop.cc",)
    (attachment,) = message.attachments
    assert (attachment.filename, attachment.content_type) == ("a.pdf", "application/pdf")
    assert attachment.read() == b"\x00\x01"


def test_fetch_html_only():
    message = fetch("Content-Type: text/html; charset=utf-8\n\n<p>Olá</p>")
    assert (message.text, message.html, message.attachments) == ("Olá", "<p>Olá</p>", ())


def test_fetch_survives_an_unknown_charset():
    assert fetch("Content-Type: text/plain; charset=made-up\n\nhello").text == "hello"


def test_fetch_falls_back_to_the_provided_html():
    assert fetch("", html="<p>Hi</p>").text == "Hi"


def test_attached_email():
    inner = EmailMessage()
    inner["Subject"] = "Inner"
    inner.set_content("inside")
    mail = EmailMessage()
    mail.set_content("outside")
    mail.add_attachment(inner)
    message = fetch(mail.as_string())
    assert message.text == "outside"
    assert b"Subject: Inner" in message.attachments[0].read()


def test_missing_message():
    provider, _ = provider_with({"message": None})
    with pytest.raises(MessageNotFound):
        provider.create_inbox().get("nope")


def test_delete_message():
    provider, seen = provider_with({"delete": True})
    provider.create_inbox("me").delete_message("abc")
    assert seen[0]["query"].startswith("mutation")
    assert seen[0]["variables"] == {"mailbox": "me", "id": "abc"}


def test_query_errors():
    provider, _ = provider_with(errors=[{"message": "no such field"}])
    with pytest.raises(UnexpectedResponse, match="no such field"):
        provider.create_inbox().messages()
