"""Provider and Inbox behaviour that is the same whatever the service."""

from __future__ import annotations

import json

import httpx
import pytest

from tempmail_sdk import (
    Feature,
    InboxState,
    InvalidAddress,
    Message,
    MessageNotFound,
    MessageSummary,
    Provider,
    ProviderUnavailable,
    RateLimited,
    TempMailError,
    UnexpectedResponse,
    UnsupportedFeature,
    WaitTimeout,
)


class Fake(Provider):
    name = "fake"
    base_url = "https://fake.test"
    features = frozenset({Feature.CUSTOM_NAME, Feature.CHOOSE_DOMAIN})

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.mail: list[tuple[str, str, str]] = []  # id, sender, subject; oldest first
        self.missing: set[str] = set()
        self.fetched: list[str] = []
        self.on_list = lambda: None

    def _domains(self):
        return ["one.test", "two.test"]

    def _create(self, name, domain):
        return InboxState(f"{name}@{domain or 'one.test'}", {"key": "k"})

    def _list(self, state):
        self.on_list()
        return [MessageSummary(*item) for item in reversed(self.mail)]

    def _fetch(self, state, message_id):
        self.fetched.append(message_id)
        if message_id in self.missing:
            raise MessageNotFound(message_id)
        _, sender, subject = next(item for item in self.mail if item[0] == message_id)
        return Message(message_id, sender, (state.address,), subject, None, f"body {message_id}")


class Bare(Fake):
    features = frozenset()


def answering(*responses):
    """A transport that gives each response in turn, plus the list of requests it saw."""
    queue, seen = list(responses), []

    def handler(request):
        seen.append(request)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    return httpx.MockTransport(handler), seen


# Creating and restoring


def test_random_names_are_valid_and_differ():
    provider = Fake()
    first, second = provider.create_inbox(), provider.create_inbox()
    assert first.address != second.address
    assert len(first.address.partition("@")[0]) == 14


def test_custom_name_and_domain():
    assert Fake().create_inbox("Some.Name", domain="TWO.test").address == "some.name@two.test"


@pytest.mark.parametrize("name", ["", "a b", "a@b", "-a", "a.", "é"])
def test_bad_names_are_rejected(name):
    with pytest.raises(InvalidAddress):
        Fake().create_inbox(name)


def test_unknown_domain_lists_the_real_ones():
    with pytest.raises(InvalidAddress, match=r"one\.test, two\.test"):
        Fake().create_inbox(domain="three.test")


def test_unsupported_features():
    provider = Bare()
    inbox = provider.create_inbox()
    for attempt in (
        lambda: provider.create_inbox("name"),
        lambda: provider.create_inbox(domain="one.test"),
        lambda: inbox.delete_message("1"),
        inbox.delete,
    ):
        with pytest.raises(UnsupportedFeature):
            attempt()


def test_saved_inbox_survives_json_and_remembers_returned_messages(clock):
    provider = Fake()
    provider.mail = [("1", "a", "verify"), ("2", "a", "reset")]
    inbox = provider.create_inbox()
    assert inbox.wait_for_message().id == "1"

    restored = provider.restore(json.loads(json.dumps(inbox.to_dict())))
    assert restored.address == inbox.address
    assert restored.wait_for_message().id == "2"


@pytest.mark.parametrize(
    "change", [{"version": 2}, {"provider": "other"}, {"data": None}, {"data": 5}, {"returned": 5}]
)
def test_bad_saved_inboxes(change):
    provider = Fake()
    with pytest.raises(TempMailError):
        provider.restore({**provider.create_inbox().to_dict(), **change})


# Waiting


def test_wait_returns_each_message_once_oldest_first(clock):
    provider = Fake()
    provider.mail = [("1", "a", "x"), ("2", "a", "y")]
    inbox = provider.create_inbox()
    assert [inbox.wait_for_message().id, inbox.wait_for_message().id] == ["1", "2"]
    with pytest.raises(WaitTimeout):
        inbox.wait_for_message(timeout=1)


def test_wait_polls_until_mail_arrives(clock):
    provider = Fake()
    provider.on_list = lambda: clock.now >= 1012 and provider.mail.append(("1", "a", "x"))
    assert provider.create_inbox().wait_for_message(timeout=60).id == "1"
    assert clock.sleeps == [5, 5, 5]


def test_wait_filters(clock):
    provider = Fake()
    provider.mail = [("1", "news@a.test", "Hi"), ("2", "no-reply@b.test", "Please VERIFY"), ("3", "c", "z")]
    inbox = provider.create_inbox()
    assert inbox.wait_for_message(subject="verify", sender="B.TEST").id == "2"
    assert provider.fetched == ["2"]  # filtered on the summary alone
    assert inbox.wait_for_message(match=lambda message: "body 3" in message.text).id == "3"
    # A message passed over by one call is still there for the next.
    assert inbox.wait_for_message().id == "1"


def test_wait_fetches_a_rejected_message_only_once(clock):
    provider = Fake()
    provider.mail = [("1", "a", "x")]
    with pytest.raises(WaitTimeout):
        provider.create_inbox().wait_for_message(match=lambda message: False, timeout=20)
    assert provider.fetched == ["1"]


def test_wait_skips_messages_that_vanish(clock):
    provider = Fake()
    provider.mail, provider.missing = [("1", "a", "x"), ("2", "a", "y")], {"1"}
    assert provider.create_inbox().wait_for_message().id == "2"


def test_wait_timeout_never_oversleeps_and_is_a_timeout_error(clock):
    with pytest.raises(TimeoutError):
        Fake().create_inbox().wait_for_message(timeout=7)
    assert clock.sleeps == [5, 2]


def test_wait_rides_out_outages_and_respects_retry_after(clock):
    provider = Fake()
    problems = [ProviderUnavailable("down"), RateLimited("slow", retry_after=30)]

    def on_list():
        if problems:
            raise problems.pop(0)
        provider.mail = [("1", "a", "x")]

    provider.on_list = on_list
    assert provider.create_inbox().wait_for_message().id == "1"
    assert clock.sleeps == [5, 30]


def test_wait_reports_the_outage_that_caused_the_timeout(clock):
    provider = Fake()

    def on_list():
        raise ProviderUnavailable("down")

    provider.on_list = on_list
    with pytest.raises(WaitTimeout, match="down") as caught:
        provider.create_inbox().wait_for_message(timeout=1)
    assert isinstance(caught.value.__cause__, ProviderUnavailable)


# Requests


def test_requests_identify_the_sdk():
    transport, seen = answering(httpx.Response(200))
    Fake(transport=transport)._request("GET", "/")
    assert seen[0].headers["User-Agent"].startswith("tempmail-sdk/")


@pytest.mark.parametrize("failure", [httpx.ReadTimeout("slow"), httpx.Response(502)])
def test_safe_requests_are_retried(clock, failure):
    transport, seen = answering(failure, httpx.Response(200))
    assert Fake(transport=transport)._request("GET", "/").status_code == 200
    assert len(seen) == 2


@pytest.mark.parametrize("failure", [httpx.ReadTimeout("slow"), httpx.Response(502)])
def test_unsafe_requests_are_not_repeated(clock, failure):
    transport, seen = answering(failure, httpx.Response(200))
    with pytest.raises(ProviderUnavailable):
        Fake(transport=transport)._request("POST", "/")
    assert len(seen) == 1


def test_unsafe_requests_are_retried_when_never_sent(clock):
    transport, _ = answering(httpx.ConnectError("refused"), httpx.Response(200))
    assert Fake(transport=transport)._request("POST", "/").status_code == 200


def test_gives_up_after_the_retries(clock):
    transport, seen = answering(*[httpx.Response(500)] * 3)
    with pytest.raises(ProviderUnavailable, match="500"):
        Fake(transport=transport)._request("GET", "/")
    assert len(seen) == 3
    assert clock.sleeps == [0.5, 1.0]


@pytest.mark.parametrize(("header", "expected"), [({"Retry-After": "12"}, 12), ({}, None)])
def test_rate_limit(header, expected):
    transport, _ = answering(httpx.Response(429, headers=header))
    with pytest.raises(RateLimited) as caught:
        Fake(transport=transport)._request("GET", "/")
    assert caught.value.retry_after == expected


def test_forbidden_means_unavailable():
    transport, _ = answering(httpx.Response(403))
    with pytest.raises(ProviderUnavailable, match="403"):
        Fake(transport=transport)._request("GET", "/")


@pytest.mark.parametrize("response", [httpx.Response(200, text="<html>"), httpx.Response(404, json={})])
def test_json_rejects_anything_but_successful_json(response):
    with pytest.raises(UnexpectedResponse):
        Fake()._json(response)
