"""Turning message bodies into text, links and verification codes."""

from __future__ import annotations

import re
from html.parser import HTMLParser

_SKIPPED_TAGS = {"head", "script", "style", "title"}
_BLOCK_TAGS = {
    "address", "article", "blockquote", "br", "div", "footer", "h1", "h2", "h3", "h4", "h5",
    "h6", "header", "hr", "li", "ol", "p", "pre", "section", "table", "td", "th", "tr", "ul",
}  # fmt: skip
# Invisible characters that senders use to pad the inbox preview.
_INVISIBLE = re.compile("[\u00ad\u034f\u200b-\u200f\u2060\ufeff]")

_URL = re.compile(r"https?://[^\s<>\"'\]]+", re.IGNORECASE)

_CODE = re.compile(
    r"""
    (?<![\w#$€£/.,=&?@+]) (?<!\d-)
    (?:
        (?P<split>\d{3}[ -]\d{3}) (?![ -]?\d)
      | (?P<digits>\d{4,8})
      | (?P<mixed>(?=[A-Z]*\d)(?=\d*[A-Z])[A-Z0-9]{5,8})
    )
    (?![\w@/%]) (?![-.,:]\d)
    """,
    re.VERBOSE,
)
_CODE_HINT = re.compile(r"\b(?:code|otp|pin|passcode|verification|verify|security)\b", re.IGNORECASE)
_YEAR = re.compile(r"(?:19|20)\d\d")
_HINT_DISTANCE = 80


class _HTMLReader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.links: list[str] = []
        self._skipping: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "body":
            self._skipping = None  # tolerate a <head> that is never closed
        if self._skipping:
            return
        if tag in _SKIPPED_TAGS:
            self._skipping = tag
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")
        if tag == "a":
            href = (dict(attrs).get("href") or "").strip()
            if href.lower().startswith(("http://", "https://")):
                self.links.append(href)

    def handle_endtag(self, tag: str) -> None:
        if tag == self._skipping:
            self._skipping = None
        elif not self._skipping and tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self.parts.append(data)


def _read_html(html: str) -> _HTMLReader:
    reader = _HTMLReader()
    reader.feed(html)
    reader.close()
    return reader


def html_to_text(html: str) -> str:
    text = _INVISIBLE.sub("", "".join(_read_html(html).parts))
    lines = (" ".join(line.split()) for line in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def find_links(text: str, html: str | None) -> list[str]:
    """Every distinct http(s) link, in order of appearance, HTML links first."""
    links = _read_html(html).links if html else []
    for match in _URL.finditer(text):
        url = match.group().rstrip(".,;:!?")
        if url.endswith(")") and url.count("(") < url.count(")"):
            url = url[:-1]
        links.append(url)
    return list(dict.fromkeys(links))


def find_codes(text: str) -> list[str]:
    """Likely verification codes, those closest to words like "code" first.

    Years and mixed letter/digit tokens only count when such a word is nearby,
    since on their own they are usually something else.
    """
    text = _URL.sub(" ", text)
    hints = [match.span() for match in _CODE_HINT.finditer(text)]
    found: list[tuple[int, int, str]] = []
    for match in _CODE.finditer(text):
        distance = min(
            (max(start - match.end(), match.start() - end, 0) for start, end in hints),
            default=_HINT_DISTANCE + 1,
        )
        near = distance <= _HINT_DISTANCE
        code = match.group()
        if not near and (match["mixed"] or _YEAR.fullmatch(code)):
            continue
        rank = distance if near else _HINT_DISTANCE + 1
        found.append((rank, match.start(), re.sub(r"[ -]", "", code)))
    return list(dict.fromkeys(code for _, _, code in sorted(found)))
