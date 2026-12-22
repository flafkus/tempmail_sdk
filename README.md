# tempmail_sdk

One Python interface to several temporary mail services.

```python
from tempmail_sdk import GuerrillaMail

with GuerrillaMail() as mail:
    inbox = mail.create_inbox()
    print(inbox.address)

    message = inbox.wait_for_message(timeout=120)
    print(message.subject, message.codes, message.links)
```

## Install

```bash
pip install tempmail_sdk
```

Needs Python 3.10 or newer. For SOCKS proxies, install `tempmail_sdk[socks]`.

## Providers

| Class | Name | Who can read an inbox | Choose the domain | Attachments | Delete |
|---|---|---|---|---|---|
| `GuerrillaMail` | `guerrillamail` | Anyone who knows the address | Yes | Yes | Messages |
| `Maildrop` | `maildrop` | Anyone who knows the address | No | Yes | Messages |
| `MailTM` | `mailtm` | Only you | Yes | Yes | Messages and inbox |
| `MailGW` | `mailgw` | Only you | Yes | Yes | Messages and inbox |

In December 2026, mail.tm was offering no domains and mail.gw was unreachable. Until they
recover, creating an inbox there raises `NoDomainsAvailable` or `ProviderUnavailable`.

Services delete mail quickly (Guerrilla Mail keeps it for an hour) and can disappear
altogether. Don't use a temporary address for an account you would mind losing.

## Usage

### Creating an inbox

```python
mail.create_inbox()  # random and hard to guess
mail.create_inbox("some-name")
mail.create_inbox(domain="grr.la")  # one of mail.domains()
```

Some sites block known temporary mail domains. If one is refused, try another domain or provider.

### Reading mail

```python
for summary in inbox.messages():  # newest first: sender, subject, received_at
    message = inbox.get(summary)  # the full message
    message.text, message.html, message.attachments
```

- `message.links` has every link, and `message.codes` the likely verification codes, best guess first.
- `message.find(r"token=(\w+)")` searches the subject and text for a pattern of your own.
- `attachment.read()` returns an attachment's bytes.
- `message.raw` is the provider's own response.

### Waiting for mail

```python
inbox.wait_for_message(subject="verify", sender="example.com", timeout=60)
inbox.wait_for_message(match=lambda message: message.codes)
```

This returns the oldest match it has not returned before, including mail that had already
arrived. It raises `WaitTimeout` if nothing matches in time.

### Keeping an inbox

```python
saved = inbox.to_dict()  # JSON-friendly; may contain a password
inbox = mail.restore(saved)
```

With `MailTM` and `MailGW` you can also open an existing account: `mail.login(address, password)`.

### Options and errors

```python
GuerrillaMail(proxy="http://user:pass@host:8080", timeout=10, retries=2)
```

Every error derives from `TempMailError`. The ones worth handling are `ProviderUnavailable`
(which includes `RateLimited` and `NoDomainsAvailable`), `InvalidAddress`, `AuthError`,
`MessageNotFound`, `UnsupportedFeature` and `WaitTimeout`.

## Command line

```bash
tempmail new --wait                    # create an inbox and print the first message
tempmail new --save inbox.json         # keep it for later
tempmail open inbox.json
tempmail domains --provider guerrillamail
```

## Upgrading from 1.x

2.0 is a rewrite, and the `mail_tm` and `mail_gw` modules are gone. To stay on the old
version, pin `tempmail_sdk==1.1`.

| 1.x | 2.0 |
|---|---|
| `from mail_tm import Account` | `from tempmail_sdk import MailTM` |
| `Account()` | `MailTM().create_inbox()` |
| `Account(address, password)` | `MailTM().login(address, password)` |
| `account.get_message(0)` | `inbox.get(inbox.messages()[0])` |
| `account.destroy()` | `inbox.delete()` |
| `set_proxies(...)` | `MailTM(proxy=...)` |

## Development

```bash
pip install -e . mypy pytest ruff
pytest                                 # uses simulated services
pytest -m live                         # checks the real ones
```

To add a provider, subclass `Provider` and register it in `providers/__init__.py`;
`providers/maildrop.py` is the simplest example.

## Credits

This began as a fork of [mail_gw](https://github.com/yxzlwz/mail_gw) by
[yxzlwz](https://github.com/yxzlwz). MIT licensed.
