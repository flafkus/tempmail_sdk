"""Proxies, using real ones on this machine."""

from __future__ import annotations

import base64
import socket
import threading
from http.server import BaseHTTPRequestHandler
from socketserver import ThreadingTCPServer

import pytest

import tempmail_sdk._proxy
from tempmail_sdk import InboxState, Provider, ProviderUnavailable, create_inbox


class Service(Provider):
    name = "service"
    base_url = "http://service.test"  # does not exist, so only a proxy can answer for it
    public_inboxes = True

    def _domains(self):
        return self._json(self._request("GET", "/domains"))

    def _create(self, name, domain):
        self._json(self._request("POST", "/create"))
        return InboxState("me@service.test")

    def _list(self, state):
        self._json(self._request("GET", "/list"))
        return []

    def _fetch(self, state, message_id):
        raise NotImplementedError


class Secure(Service):
    name = "secure"
    base_url = "https://service.test"


class Proxy:
    """Answers every request itself. Set ``status`` or ``delay`` to make it misbehave."""

    def __init__(self) -> None:
        self.status = 200
        self.delay = 0.0
        self.seen: list[str] = []
        self.auth: str | None = None
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.seen.append(f"{self.command} {self.path}")
                outer.auth = self.headers.get("Proxy-Authorization")
                threading.Event().wait(outer.delay)  # unlike time.sleep, not affected by the fake clock
                self.send_response(outer.status)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"[]")

            do_POST = do_CONNECT = do_GET

            def log_message(self, *args):
                pass

        # HTTPServer would look up its own host name, which can take seconds.
        self.server = ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.address = f"127.0.0.1:{self.server.server_address[1]}"
        self.url = f"http://{self.address}"
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def proxies():
    running = [Proxy(), Proxy()]
    yield running
    for proxy in running:
        proxy.stop()


@pytest.fixture
def dead():
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        port = closed.getsockname()[1]
    return f"http://127.0.0.1:{port}"


def test_everything_goes_through_the_proxy(proxies):
    proxy = proxies[0]
    url = f"http://user:p%40ss@{proxy.address}"
    with create_inbox(provider=Service, proxy=url) as inbox:
        inbox.messages()
        assert inbox.provider.proxy == url
    assert proxy.seen == ["POST http://service.test/create", "GET http://service.test/list"]
    assert proxy.auth == "Basic " + base64.b64encode(b"user:p@ss").decode()


def test_a_proxy_that_cannot_be_reached_is_passed_over_for_good(proxies, dead):
    first, second = proxies
    with create_inbox(provider=Service, proxy=iter([dead, first.url, second.url])) as inbox:
        inbox.messages()
        assert inbox.provider.proxy == first.url
    assert len(first.seen) == 2
    assert not second.seen


def test_a_proxy_that_refuses_to_connect_is_passed_over(proxies):
    first, second = proxies
    first.status = second.status = 407
    with pytest.raises(ProviderUnavailable, match="could not reach secure through a proxy: 407"):
        create_inbox(provider=Secure, proxy=[first.url, second.url])
    assert first.seen == second.seen == ["CONNECT service.test:443"]


def test_a_proxy_that_stalls_is_replaced_without_repeating_unsafe_requests(proxies):
    first, second = proxies
    first.delay = 0.5
    with Service(proxy=[first.url, second.url], timeout=0.1) as provider:
        with pytest.raises(ProviderUnavailable):
            provider.create_inbox()
        assert not second.seen
        assert provider.proxy == second.url
        provider.create_inbox()


def test_safe_requests_move_on_from_a_stalled_proxy(proxies, clock):
    first, second = proxies
    first.delay = 0.5
    with Service(proxy=[first.url, second.url], timeout=0.1) as provider:
        assert provider.domains() == []
        assert provider.proxy == second.url


@pytest.mark.parametrize("status", [403, 429, 500])
def test_a_refusal_by_the_service_does_not_change_the_proxy(proxies, status):
    first, second = proxies
    first.status = status
    with Service(proxy=[first.url, second.url], retries=0) as provider:
        with pytest.raises(ProviderUnavailable):
            provider.domains()
        assert provider.proxy == first.url
    assert not second.seen


def test_the_next_provider_starts_with_the_proxy_that_works(proxies, dead):
    first = proxies[0]
    tried = []

    class Failing(Service):
        def _create(self, name, domain):
            super()._create(name, domain)
            raise ProviderUnavailable("down")

    class Next(Service):
        def _create(self, name, domain):
            tried.extend(self._proxies.urls)
            return super()._create(name, domain)

    create_inbox(provider=[Failing, Next], proxy=[dead, first.url]).close()
    assert tried == [first.url, dead]


def test_never_connects_directly(dead):
    with pytest.raises(ValueError, match="no proxies"):
        create_inbox(provider=Service, proxy=[])
    with pytest.raises(ProviderUnavailable, match="through a proxy"):
        create_inbox(provider=Service, proxy=[dead, dead])


def test_no_proxy():
    with Service() as provider:
        assert provider.proxy is None


def test_the_scheme_is_optional():
    with Service(proxy="user:pass@host.test:8080") as provider:
        assert provider.proxy == "http://user:pass@host.test:8080"


@pytest.mark.parametrize("url", ["", "http://", "ftp://host:1", "http://host:80:user:hunter2"])
def test_bad_proxies_are_reported_without_the_password(url):
    with pytest.raises(ValueError, match="invalid proxy") as caught:
        Service(proxy=url)
    assert "hunter2" not in str(caught.value)


def test_socks_without_the_extra(monkeypatch):
    monkeypatch.setattr(tempmail_sdk._proxy, "find_spec", lambda name: None)
    with pytest.raises(ImportError, match=r"tempmail_sdk\[socks\]"):
        Service(proxy="socks5://host.test:1080")
