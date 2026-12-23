from __future__ import annotations

from typing import Literal

from ..client import Provider
from .guerrilla import GuerrillaMail
from .maildrop import Maildrop
from .mailtm import DuckMail, MailGW, MailTM
from .temptf import TempTF

#: The names in PROVIDERS, spelled out so that editors can suggest them.
ProviderName = Literal["guerrillamail", "maildrop", "duckmail", "mailtm", "mailgw", "temptf"]

#: Every built-in provider, by name.
PROVIDERS: dict[str, type[Provider]] = {
    provider.name: provider for provider in (GuerrillaMail, Maildrop, DuckMail, MailTM, MailGW, TempTF)
}

__all__ = ["PROVIDERS", "DuckMail", "GuerrillaMail", "MailGW", "MailTM", "Maildrop", "ProviderName", "TempTF"]
