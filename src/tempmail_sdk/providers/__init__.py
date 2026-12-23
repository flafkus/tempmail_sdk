from __future__ import annotations

from typing import Literal

from ..client import Provider
from .dropmail import DropMail
from .guerrilla import GuerrillaMail
from .maildrop import Maildrop
from .mailtm import MailGW, MailTM
from .temptf import TempTF

#: The names in PROVIDERS, spelled out so that editors can suggest them.
ProviderName = Literal["guerrillamail", "maildrop", "dropmail", "mailtm", "mailgw", "temptf"]

#: Every built-in provider, by name.
PROVIDERS: dict[str, type[Provider]] = {
    provider.name: provider for provider in (GuerrillaMail, Maildrop, DropMail, MailTM, MailGW, TempTF)
}

__all__ = ["PROVIDERS", "DropMail", "GuerrillaMail", "MailGW", "MailTM", "Maildrop", "ProviderName", "TempTF"]
