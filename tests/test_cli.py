from __future__ import annotations

import json
import stat
import sys

import pytest

from tempmail_sdk import Attachment, InboxState, Message, MessageSummary, Provider
from tempmail_sdk.cli import main
from tempmail_sdk.providers import PROVIDERS

MESSAGE = Message(
    id="1",
    sender="shop\x1b[2J@example.com",
    to=(),
    subject="Verify",
    received_at=None,
    text="Your code is 482913",
    html='<a href="https://example.com/go">go</a>',
    attachments=(Attachment("a.pdf", "application/pdf", lambda: b""),),
)


class Fake(Provider):
    name = "guerrillamail"
    base_url = "https://fake.test"
    mail = (MESSAGE,)

    def _domains(self):
        return ["one.test", "two.test"]

    def _create(self, name, domain):
        return InboxState("me@one.test")

    def _list(self, state):
        return [MessageSummary(item.id, item.sender, item.subject) for item in self.mail]

    def _fetch(self, state, message_id):
        return MESSAGE


@pytest.fixture(autouse=True)
def fake_provider(monkeypatch):
    monkeypatch.setitem(PROVIDERS, "guerrillamail", Fake)


def test_new_and_wait(capsys):
    assert main(["new", "--wait"]) == 0
    out = capsys.readouterr().out
    assert "Address: me@one.test" in out
    assert "Codes:   482913" in out
    assert "Files:   a.pdf" in out
    assert "https://example.com/go" in out
    assert "\x1b" not in out


def test_save_and_reopen(tmp_path, capsys):
    path = tmp_path / "inbox.json"
    assert main(["new", "--save", str(path)]) == 0
    if sys.platform != "win32":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert main(["open", str(path)]) == 0
    assert "482913" in capsys.readouterr().out

    assert main(["open", str(path), "--wait"]) == 0
    assert json.loads(path.read_text())["returned"] == ["1"]


def test_save_never_overwrites(tmp_path, capsys):
    path = tmp_path / "inbox.json"
    path.write_text("precious")
    assert main(["new", "--save", str(path)]) == 1
    assert path.read_text() == "precious"
    assert "already exists" in capsys.readouterr().err


@pytest.mark.parametrize("content", ["not json", "[]", "{}", '{"provider": "gone"}'])
def test_open_rejects_other_files(tmp_path, capsys, content):
    path = tmp_path / "other.json"
    path.write_text(content)
    assert main(["open", str(path)]) == 1
    assert "not a saved inbox" in capsys.readouterr().err


def test_open_empty_inbox(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(Fake, "mail", ())
    path = tmp_path / "inbox.json"
    main(["new", "--save", str(path)])
    assert main(["open", str(path)]) == 0
    assert "No messages." in capsys.readouterr().out


def test_domains_and_providers(capsys):
    assert main(["domains"]) == 0
    assert capsys.readouterr().out.split() == ["one.test", "two.test"]
    assert main(["providers"]) == 0
    assert "mailtm" in capsys.readouterr().out


def test_proxies(capsys, monkeypatch):
    used = []
    monkeypatch.setattr(Fake, "_domains", lambda self: used.extend(self._proxies.urls) or [])
    assert main(["domains", "--proxy", "one.test:8080", "--proxy", "http://two.test:8080"]) == 0
    assert used == ["http://one.test:8080", "http://two.test:8080"]


def test_bad_proxy_is_a_usage_error(capsys):
    with pytest.raises(SystemExit):
        main(["domains", "--proxy", "http://host:80:user:hunter2"])
    err = capsys.readouterr().err
    assert "invalid proxy" in err
    assert "hunter2" not in err


def test_errors_are_one_line(capsys):
    assert main(["new", "--name", "x"]) == 1
    assert capsys.readouterr().err == "tempmail: guerrillamail does not support custom_name\n"
