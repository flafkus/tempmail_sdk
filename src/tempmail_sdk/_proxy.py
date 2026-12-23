from __future__ import annotations

from collections.abc import Iterable
from importlib.util import find_spec

import httpx

#: Failures that happen before the request is sent, so it is always safe to send it again.
NEVER_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.ProxyError)


class ProxyTransport(httpx.BaseTransport):
    """Sends requests through the current proxy, moving on to the next one when it fails."""

    def __init__(self, proxies: str | Iterable[str]) -> None:
        self._urls = [normalise_proxy(url) for url in ([proxies] if isinstance(proxies, str) else proxies)]
        if not self._urls:
            # Connecting directly instead would expose the address the caller wanted hidden.
            raise ValueError("no proxies given")
        context = httpx.create_ssl_context()  # slow to make, so share it
        self._transports = [httpx.HTTPTransport(proxy=url, verify=context) for url in self._urls]
        self._current = 0

    @property
    def urls(self) -> list[str]:
        """Every proxy in the order they will be tried, the current one first."""
        return self._urls[self._current :] + self._urls[: self._current]

    def skip(self) -> None:
        self._current = (self._current + 1) % len(self._urls)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        failed = 0
        while True:
            try:
                return self._transports[self._current].handle_request(request)
            except NEVER_SENT:
                self.skip()
                failed += 1
                if failed == len(self._urls):
                    raise

    def close(self) -> None:
        for transport in self._transports:
            transport.close()


def normalise_proxy(url: str) -> str:
    """Check a proxy URL and add the scheme if it has none. Errors leave out the URL's password."""
    full = url if "://" in url else f"http://{url}"
    try:
        proxy = httpx.Proxy(full)
    except (ValueError, httpx.InvalidURL):
        proxy = None
    if proxy is None or not proxy.url.host:
        raise ValueError(
            "invalid proxy: use a URL such as http://user:pass@host:8080 or socks5://host:1080"
        ) from None
    if proxy.url.scheme.startswith("socks") and find_spec("socksio") is None:
        raise ImportError("SOCKS proxies need an extra package: pip install 'tempmail_sdk[socks]'")
    return full
