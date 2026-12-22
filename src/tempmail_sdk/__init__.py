"""One interface to several temporary mail services."""

from ._version import __version__
from .client import Provider
from .errors import (
    AddressTaken,
    AuthError,
    InvalidAddress,
    MessageNotFound,
    NoDomainsAvailable,
    ProviderUnavailable,
    RateLimited,
    TempMailError,
    UnexpectedResponse,
    UnsupportedFeature,
    WaitTimeout,
)
from .inbox import Inbox, InboxState
from .models import Attachment, Feature, Message, MessageSummary
from .providers import PROVIDERS, GuerrillaMail, Maildrop, MailGW, MailTM

__all__ = [
    "PROVIDERS",
    "AddressTaken",
    "Attachment",
    "AuthError",
    "Feature",
    "GuerrillaMail",
    "Inbox",
    "InboxState",
    "InvalidAddress",
    "MailGW",
    "MailTM",
    "Maildrop",
    "Message",
    "MessageNotFound",
    "MessageSummary",
    "NoDomainsAvailable",
    "Provider",
    "ProviderUnavailable",
    "RateLimited",
    "TempMailError",
    "UnexpectedResponse",
    "UnsupportedFeature",
    "WaitTimeout",
    "__version__",
]
