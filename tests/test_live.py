"""Checks against the real services: ``pytest -m live``. No mail is sent or read."""

from __future__ import annotations

import pytest

from tempmail_sdk import PROVIDERS, Feature, MessageNotFound, NoDomainsAvailable

pytestmark = pytest.mark.live


@pytest.mark.parametrize("name", PROVIDERS)
def test_provider_works(name):
    with PROVIDERS[name]() as provider:
        try:
            inbox = provider.create_inbox()
        except NoDomainsAvailable as error:
            pytest.xfail(str(error))
        assert inbox.messages() == []
        assert provider.restore(inbox.to_dict()).messages() == []
        with pytest.raises(MessageNotFound):
            inbox.get("999999999999")
        if Feature.DELETE_INBOX in provider.features:
            inbox.delete()
