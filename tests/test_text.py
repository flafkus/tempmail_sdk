import pytest

from tempmail_sdk import Message
from tempmail_sdk._text import find_codes, find_links, html_to_text


@pytest.mark.parametrize(
    ("text", "codes"),
    [
        ("Your verification code is 482913.", ["482913"]),
        ("Code:482913", ["482913"]),
        ("G-482913 is your Google verification code", ["482913"]),
        ("Your code: 482 913", ["482913"]),
        ("Your code: 482-913", ["482913"]),
        ("Enter AB12CD as your security code", ["AB12CD"]),
        ("Order 55512345 shipped. Your login code is 9021", ["9021", "55512345"]),
        ("Your code is 2026", ["2026"]),
        ("Copyright 2026 Example Ltd", []),
        ("Uses AES256 encryption", []),
        ("Pay $1234 or 1234.56 by 2026-12-22", []),
        ("Call +1 (555) 123-4567 now", []),
        ("Your code is at https://example.com/123456", []),
        ("Code 1234, again: 1234", ["1234"]),
    ],
)
def test_find_codes(text, codes):
    assert find_codes(text) == codes


def test_find_links_merges_html_and_text_without_duplicates():
    html = '<a href="https://a.test/x?a=1&amp;b=2">go</a> <a href="mailto:me@a.test">mail</a>'
    text = "See https://a.test/x?a=1&b=2, or (https://b.test/y)."
    assert find_links(text, html) == ["https://a.test/x?a=1&b=2", "https://b.test/y"]


def test_find_links_keeps_balanced_brackets():
    assert find_links("https://a.test/wiki/X_(y)", None) == ["https://a.test/wiki/X_(y)"]


def test_html_to_text():
    html = (
        "<html><head><title>no</title><style>p {}</style></head><body><p>Hello&nbsp;<b>you</b></p>"
        "<script>no()</script><div>Line one<br>Line\n two &amp; more\u200c</div></body></html>"
    )
    assert html_to_text(html) == "Hello you\n\nLine one\nLine\ntwo & more"


def test_html_to_text_survives_unclosed_head():
    assert html_to_text("<head><meta><body>Hello") == "Hello"


def test_message_find():
    message = Message("1", "a@b.test", (), "Ref 77", None, "token=abc")
    assert message.find(r"\d+") == "77"
    assert message.find(r"token=(\w+)") == "abc"
    assert message.find("missing") is None
