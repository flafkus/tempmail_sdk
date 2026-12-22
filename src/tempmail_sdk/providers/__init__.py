from __future__ import annotations

from ..client import Provider
from .guerrilla import GuerrillaMail
from .maildrop import Maildrop
from .mailtm import MailGW, MailTM
from .temptf import TempTF

#: Every built-in provider, by name.
PROVIDERS: dict[str, type[Provider]] = {
    provider.name: provider for provider in (GuerrillaMail, Maildrop, MailTM, MailGW, TempTF)
}

__all__ = ["PROVIDERS", "GuerrillaMail", "MailGW", "MailTM", "Maildrop", "TempTF"]
