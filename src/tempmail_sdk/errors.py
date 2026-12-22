"""Everything this package raises on purpose derives from TempMailError."""

from __future__ import annotations


class TempMailError(Exception):
    """Base class for all errors raised by tempmail_sdk."""


class ProviderUnavailable(TempMailError):
    """The service could not be reached, refused the request, or is failing."""


class RateLimited(ProviderUnavailable):
    """The service asked us to slow down. ``retry_after`` is in seconds, if given."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class NoDomainsAvailable(ProviderUnavailable):
    """The service is up but currently offers no domains to create addresses on."""


class UnexpectedResponse(TempMailError):
    """The service answered with something this version does not understand."""


class AuthError(TempMailError):
    """The service rejected the credentials or API key."""


class InvalidAddress(TempMailError):
    """The requested name or domain is not accepted by the service."""


class AddressTaken(InvalidAddress):
    """The requested address already belongs to someone else."""


class MessageNotFound(TempMailError):
    """The message does not exist, or the service has already deleted it."""


class UnsupportedFeature(TempMailError):
    """The provider has no equivalent for the requested operation."""


class WaitTimeout(TempMailError, TimeoutError):
    """No matching message arrived in time."""
