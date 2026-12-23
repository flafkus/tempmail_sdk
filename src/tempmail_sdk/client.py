from __future__ import annotations

import re
import secrets
import string
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Mapping
from typing import Any, ClassVar, TypeVar

import httpx

from ._proxy import NEVER_SENT, ProxyTransport
from ._version import __version__
from .errors import (
    InvalidAddress,
    ProviderUnavailable,
    RateLimited,
    TempMailError,
    UnexpectedResponse,
    UnsupportedFeature,
)
from .inbox import Inbox, InboxState
from .models import Feature, Message, MessageSummary

_ProviderT = TypeVar("_ProviderT", bound="Provider")
_T = TypeVar("_T")
_NAME = re.compile(r"[a-z0-9](?:[a-z0-9._-]*[a-z0-9])?")


class Provider(ABC):
    """A temporary mail service.

    To add one, set the class attributes and implement the abstract methods. The base
    class deals with HTTP, retries, validation and polling, so an adapter only has to
    translate between the service's API and this package's models.

    ``proxy`` is a URL, or several to try in order. Every request goes through the current one
    until it fails, and then through the next. Without it, the ``HTTPS_PROXY`` and ``ALL_PROXY``
    environment variables apply.
    """

    #: Short identifier, used by the command line and in saved inboxes.
    name: ClassVar[str]
    base_url: ClassVar[str]
    features: ClassVar[frozenset[Feature]] = frozenset()
    #: Whether knowing an address is enough to read its mail.
    public_inboxes: ClassVar[bool] = False
    #: Default seconds between checks in ``Inbox.wait_for_message``.
    poll_interval: ClassVar[float] = 5.0

    def __init__(
        self,
        *,
        proxy: str | Iterable[str] | None = None,
        timeout: float = 10.0,
        retries: int = 2,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._retries = retries
        self._proxies = None if proxy is None else ProxyTransport(proxy)
        self._http = httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            transport=self._proxies or transport,
            headers={"User-Agent": f"tempmail-sdk/{__version__}"},
        )

    # Public API

    @property
    def proxy(self) -> str | None:
        """The proxy in use, with its password, or None if none was given."""
        return self._proxies.urls[0] if self._proxies else None

    def domains(self) -> list[str]:
        """Domains this service currently offers for new addresses."""
        return self._domains()

    def create_inbox(self, name: str | None = None, *, domain: str | None = None) -> Inbox:
        """Create an inbox. ``name`` is the part before the @; both default to random."""
        if name is None:
            name = random_name()
        else:
            self._require(Feature.CUSTOM_NAME)
            name = name.lower()
            if not _NAME.fullmatch(name):
                raise InvalidAddress(
                    f"{name!r} is not a usable name: use letters, digits, dots, hyphens and underscores"
                )
        if domain is not None:
            self._require(Feature.CHOOSE_DOMAIN)
            domain = domain.lower()
            available = self.domains()
            if domain not in available:
                raise InvalidAddress(
                    f"{self.name} does not offer {domain!r}; available: {', '.join(available) or 'none'}"
                )
        return Inbox(self, self._create(name, domain))

    def restore(self, saved: Mapping[str, Any]) -> Inbox:
        """Reopen an inbox saved with ``Inbox.to_dict``."""
        if saved.get("version") != 1:
            raise TempMailError(f"unsupported saved inbox version: {saved.get('version')!r}")
        if saved.get("provider") != self.name:
            raise TempMailError(f"this inbox belongs to {saved.get('provider')!r}, not {self.name!r}")
        try:
            state = InboxState(saved["address"], dict(saved["data"]))
            return Inbox(self, state, set(saved.get("returned", ())))
        except (KeyError, TypeError, ValueError) as error:
            raise TempMailError(f"saved inbox is damaged: {error!r}") from error

    def close(self) -> None:
        self._http.close()

    def __enter__(self: _ProviderT) -> _ProviderT:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # Implemented by each provider

    @abstractmethod
    def _domains(self) -> list[str]: ...

    @abstractmethod
    def _create(self, name: str, domain: str | None) -> InboxState: ...

    @abstractmethod
    def _list(self, state: InboxState) -> list[MessageSummary]:
        """Return summaries, newest first."""

    @abstractmethod
    def _fetch(self, state: InboxState, message_id: str) -> Message:
        """Return the message, or raise MessageNotFound."""

    def _delete_message(self, state: InboxState, message_id: str) -> None:
        raise NotImplementedError

    def _delete_inbox(self, state: InboxState) -> None:
        raise NotImplementedError

    # Helpers for providers

    def _require(self, feature: Feature) -> None:
        if feature not in self.features:
            raise UnsupportedFeature(f"{self.name} does not support {feature.value}")

    def _request(self, method: str, url: str, *, safe: bool | None = None, **kwargs: Any) -> httpx.Response:
        """Send a request, retrying brief failures.

        Requests that are not ``safe`` to repeat (by default, all but GET) are only retried
        when the connection was never made. Returns any response below 500 except 403 and
        429; other 4xx codes mean different things to different services.
        """
        safe = method == "GET" if safe is None else safe
        for attempt in range(self._retries + 1):
            if attempt:
                time.sleep(0.5 * 2 ** (attempt - 1))
            last = attempt == self._retries
            try:
                response = self._http.request(method, url, **kwargs)
            except httpx.TransportError as error:
                never_sent = isinstance(error, NEVER_SENT)
                if self._proxies and not never_sent:  # otherwise they have all been tried
                    self._proxies.skip()
                if last or not (safe or never_sent):
                    via = " through a proxy" if self._proxies else ""
                    raise ProviderUnavailable(f"could not reach {self.name}{via}: {error}") from error
                continue
            if response.status_code < 500:
                break
            if last or not safe:
                raise ProviderUnavailable(f"{self.name} is failing (HTTP {response.status_code})")

        if response.status_code == 429:
            raise RateLimited(f"{self.name} rate limit reached", _retry_after(response))
        if response.status_code == 403:
            raise ProviderUnavailable(f"{self.name} refused the request (HTTP 403)")
        return response

    def _json(self, response: httpx.Response) -> Any:
        """Decode a successful JSON response."""
        if not response.is_success:
            raise UnexpectedResponse(f"{self.name} answered with HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError as error:
            raise UnexpectedResponse(f"{self.name} did not answer with JSON") from error

    def _parse(self, parser: Callable[[Any], _T], data: Any) -> _T:
        """Run ``parser`` on response data, reporting a changed format as UnexpectedResponse."""
        try:
            return parser(data)
        except (AttributeError, IndexError, KeyError, TypeError, ValueError) as error:
            raise UnexpectedResponse(f"{self.name} answered in an unknown format: {error!r}") from error


def random_name(length: int = 14) -> str:
    """A name that is hard to guess, which is all that protects a public inbox."""
    rest = string.ascii_lowercase + string.digits
    return secrets.choice(string.ascii_lowercase) + "".join(secrets.choice(rest) for _ in range(length - 1))


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return max(0.0, float(response.headers["Retry-After"]))
    except (KeyError, ValueError):
        return None
