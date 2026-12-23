"""The ``tempmail`` command."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from typing import Any

from ._proxy import normalise_proxy
from ._version import __version__
from .errors import TempMailError
from .inbox import Inbox
from .models import Message
from .providers import PROVIDERS


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        args.run(args)
    except (TempMailError, OSError) as error:
        print(f"tempmail: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tempmail", description="Temporary inboxes from the terminal.")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(required=True, metavar="COMMAND")

    provider = argparse.ArgumentParser(add_help=False)
    provider.add_argument("-p", "--provider", choices=PROVIDERS, default="guerrillamail")
    network = argparse.ArgumentParser(add_help=False)
    network.add_argument(
        "--proxy",
        action="append",
        type=_proxy,
        metavar="URL",
        help="connect through this proxy; repeat to give others to try if it fails",
    )
    waiting = argparse.ArgumentParser(add_help=False)
    waiting.add_argument("-w", "--wait", action="store_true", help="wait for a message and print it")
    waiting.add_argument("--timeout", type=float, default=300, metavar="SECONDS", help="default: 300")

    new = commands.add_parser("new", parents=[provider, network, waiting], help="create an inbox")
    new.add_argument("-n", "--name", help="the part before the @ (default: random)")
    new.add_argument("-d", "--domain", help="one of those listed by 'tempmail domains'")
    new.add_argument("-s", "--save", metavar="FILE", help="save the inbox so 'tempmail open' can reopen it")
    new.set_defaults(run=_new)

    reopen = commands.add_parser(
        "open", parents=[network, waiting], help="show the messages in a saved inbox"
    )
    reopen.add_argument("file", metavar="FILE")
    reopen.set_defaults(run=_open)

    domains = commands.add_parser("domains", parents=[provider, network], help="list a provider's domains")
    domains.set_defaults(run=_domains)

    providers = commands.add_parser("providers", help="list the providers")
    providers.set_defaults(run=_providers)
    return parser


def _proxy(url: str) -> str:
    try:
        return normalise_proxy(url)
    except (ImportError, ValueError) as error:
        raise argparse.ArgumentTypeError(str(error)) from None


def _new(args: argparse.Namespace) -> None:
    if args.save and os.path.exists(args.save):
        raise TempMailError(f"{args.save} already exists")
    with PROVIDERS[args.provider](proxy=args.proxy) as provider:
        inbox = provider.create_inbox(args.name, domain=args.domain)
        print(f"Address: {inbox.address}", flush=True)
        if args.save:
            _save(args.save, inbox, new=True)
        if args.wait:
            _wait(inbox, args.timeout)
            if args.save:
                _save(args.save, inbox)


def _open(args: argparse.Namespace) -> None:
    with open(args.file, encoding="utf-8") as file:
        try:
            saved: Any = json.load(file)
        except ValueError as error:
            raise TempMailError(f"{args.file} is not a saved inbox") from error
    name = saved.get("provider") if isinstance(saved, dict) else None
    if name not in PROVIDERS:
        raise TempMailError(f"{args.file} is not a saved inbox")

    with PROVIDERS[name](proxy=args.proxy) as provider:
        inbox = provider.restore(saved)
        print(f"Address: {inbox.address}", flush=True)
        if args.wait:
            _wait(inbox, args.timeout)
            _save(args.file, inbox)
            return
        summaries = inbox.messages()
        for summary in reversed(summaries):
            _show(inbox.get(summary))
        if not summaries:
            print("No messages.")


def _domains(args: argparse.Namespace) -> None:
    with PROVIDERS[args.provider](proxy=args.proxy) as provider:
        for domain in provider.domains():
            print(domain)


def _providers(args: argparse.Namespace) -> None:
    for name, provider in PROVIDERS.items():
        print(f"{name:<15}{'public inboxes' if provider.public_inboxes else 'private inboxes'}")


def _wait(inbox: Inbox, timeout: float) -> None:
    print("Waiting for mail...", file=sys.stderr, flush=True)
    _show(inbox.wait_for_message(timeout=timeout))


def _show(message: Message) -> None:
    print()
    print(f"From:    {_printable(message.sender)}")
    print(f"Subject: {_printable(message.subject)}")
    if message.codes:
        print(f"Codes:   {', '.join(message.codes)}")
    if message.attachments:
        print(f"Files:   {_printable(', '.join(item.filename for item in message.attachments))}")
    print()
    print(_printable(message.text, multiline=True))
    links = [link for link in message.links if link not in message.text]
    if links:
        print("\nLinks:")
        for link in links:
            print(f"  {_printable(link)}")


def _printable(text: str, multiline: bool = False) -> str:
    """Drop control characters, so that an email cannot send commands to the terminal."""
    kept = "\n\t" if multiline else ""
    return "".join(char for char in text if char in kept or char.isprintable())


def _save(path: str, inbox: Inbox, new: bool = False) -> None:
    # The file may hold a password: keep it private, and never replace one by accident.
    flags = os.O_WRONLY | os.O_CREAT | (os.O_EXCL if new else os.O_TRUNC)
    with open(os.open(path, flags, 0o600), "w", encoding="utf-8") as file:
        json.dump(inbox.to_dict(), file, indent=2)


if __name__ == "__main__":
    sys.exit(main())
