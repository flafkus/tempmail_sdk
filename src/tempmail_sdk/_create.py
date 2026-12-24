from __future__ import annotations

from collections.abc import Iterable

from .client import Provider
from .errors import InvalidAddress, ProviderUnavailable, TempMailError, UnsupportedFeature
from .inbox import Inbox
from .providers import PROVIDERS, ProviderName


def create_inbox(
    name: str | None = None,
    *,
    domain: str | None = None,
    provider: ProviderName | type[Provider] | Iterable[ProviderName | type[Provider]] | None = None,
    proxy: str | Iterable[str] | None = None,
    timeout: float = 10.0,
    retries: int = 2,
) -> Inbox:
    """Create an inbox with the first provider that can.

    ``provider`` is a name such as ``"temptf"``, a provider class, or several of either to try in
    order. By default every provider is tried, those with private inboxes first; check
    ``Inbox.is_public`` if it matters which kind you got. Providers that do not support ``name``
    or offer ``domain`` are passed over.

    ``proxy`` is a URL, or several to try in order. The inbox stays on one until it fails, then
    moves on to the next. ``Inbox.provider.proxy`` is the one in use.

    Close the inbox when done with it, or use it in a ``with`` statement.
    """
    proxies = proxy if proxy is None or isinstance(proxy, str) else list(proxy)
    problems: list[TempMailError] = []
    for candidate in _candidates(provider):
        # No retries yet: moving on to the next provider is quicker.
        service = candidate(proxy=proxies, timeout=timeout, retries=0)
        try:
            inbox = service.create_inbox(name, domain=domain)
        except TempMailError as error:
            service.close()
            problems.append(error)
            if service._proxies:
                proxies = service._proxies.urls  # start with the one that works
        except BaseException:
            service.close()
            raise
        else:
            service._retries = retries
            inbox._owns_provider = True
            return inbox

    if len(problems) == 1:
        raise problems[0]
    summary = "no provider could create the inbox: " + "; ".join(map(str, problems))
    if all(isinstance(problem, (InvalidAddress, UnsupportedFeature)) for problem in problems):
        raise InvalidAddress(summary)
    raise ProviderUnavailable(summary)


def _candidates(
    wanted: ProviderName | type[Provider] | Iterable[ProviderName | type[Provider]] | None,
) -> list[type[Provider]]:
    if wanted is None:
        return sorted(PROVIDERS.values(), key=lambda provider: provider.public_inboxes)
    chosen = []
    for item in [wanted] if isinstance(wanted, (str, type)) else wanted:
        if isinstance(item, str):
            if item not in PROVIDERS:
                raise ValueError(f"unknown provider {item!r}; available: {', '.join(PROVIDERS)}")
            item = PROVIDERS[item]
        chosen.append(item)
    if not chosen:
        raise ValueError("no providers given")
    return chosen
