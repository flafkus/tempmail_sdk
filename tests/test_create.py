"""The global create_inbox function."""

from __future__ import annotations

from typing import ClassVar, get_args

import pytest

from tempmail_sdk import (
    PROVIDERS,
    Feature,
    InboxState,
    InvalidAddress,
    Provider,
    ProviderName,
    ProviderUnavailable,
    UnsupportedFeature,
    create_inbox,
)

BUILT_IN = tuple(PROVIDERS)


class Working(Provider):
    name = "working"
    base_url = "https://working.test"
    features = frozenset({Feature.CUSTOM_NAME, Feature.CHOOSE_DOMAIN})
    public_inboxes = True

    def _domains(self):
        return ["working.test"]

    def _create(self, name, domain):
        return InboxState(f"{name}@working.test")

    def _list(self, state):
        return []

    def _fetch(self, state, message_id):
        raise NotImplementedError


class Private(Working):
    name = "private"
    public_inboxes = False


class Fixed(Working):
    name = "fixed"
    features = frozenset()


class Down(Working):
    name = "down"
    opened: ClassVar[list[Provider]] = []

    def _create(self, name, domain):
        self.opened.append(self)
        assert self._retries == 0
        raise ProviderUnavailable("down is down")


class Broken(Down):
    name = "broken"

    def _create(self, name, domain):
        self.opened.append(self)
        raise RuntimeError("bug")


@pytest.fixture(autouse=True)
def providers(monkeypatch):
    monkeypatch.setattr(Down, "opened", [])
    for name in list(PROVIDERS):
        monkeypatch.delitem(PROVIDERS, name)
    for provider in (Down, Working, Private):
        monkeypatch.setitem(PROVIDERS, provider.name, provider)


def test_editors_know_every_provider():
    assert get_args(ProviderName) == BUILT_IN


def test_private_inboxes_come_first():
    with create_inbox() as inbox:
        assert inbox.provider.name == "private"
        assert not inbox.is_public


def test_falls_back_and_closes_what_failed():
    with create_inbox(provider=["down", Working], retries=5) as inbox:
        assert inbox.provider.name == "working"
        assert inbox.provider._retries == 5
    assert [provider._http.is_closed for provider in Down.opened] == [True]


@pytest.mark.parametrize("lone", ["working", Working])
def test_one_provider(lone):
    assert create_inbox(provider=lone).provider.name == "working"


def test_passes_over_providers_that_cannot_do_it():
    inbox = create_inbox("me", domain="working.test", provider=[Fixed, Working])
    assert inbox.address == "me@working.test"


def test_failures():
    with pytest.raises(ProviderUnavailable, match=r"^down is down$"):
        create_inbox(provider=Down)
    with pytest.raises(ProviderUnavailable, match="down is down; fixed does not support custom_name"):
        create_inbox("me", provider=[Down, Fixed])
    with pytest.raises(UnsupportedFeature):
        create_inbox("me", provider=Fixed)
    with pytest.raises(InvalidAddress, match="no provider could"):
        create_inbox(domain="other.test")


def test_other_errors_are_not_hidden():
    with pytest.raises(RuntimeError, match="bug"):
        create_inbox(provider=[Broken, Working])
    assert Down.opened[0]._http.is_closed


def test_bad_provider_lists():
    with pytest.raises(ValueError, match="unknown provider 'nope'; available: down, working, private"):
        create_inbox(provider="nope")
    with pytest.raises(ValueError, match="no providers"):
        create_inbox(provider=[])


def test_closing():
    with create_inbox() as inbox:
        assert not inbox.provider._http.is_closed
    assert inbox.provider._http.is_closed


def test_closing_leaves_a_shared_provider_open():
    with Working() as provider:
        with provider.create_inbox():
            pass
        assert not provider._http.is_closed
