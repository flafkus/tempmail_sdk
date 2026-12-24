"""One interface to several temporary mail services."""

from ._create import create_inbox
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
from .providers import (
    PROVIDERS,
    DropMail,
    DuckMail,
    GuerrillaMail,
    Maildrop,
    MailGW,
    MailTM,
    ProviderName,
    TempTF,
)

__all__ = [
    "PROVIDERS",
    "AddressTaken",
    "Attachment",
    "AuthError",
    "DropMail",
    "DuckMail",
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
    "ProviderName",
    "ProviderUnavailable",
    "RateLimited",
    "TempMailError",
    "TempTF",
    "UnexpectedResponse",
    "UnsupportedFeature",
    "WaitTimeout",
    "__version__",
    "create_inbox",
]
