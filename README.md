# tempmail_sdk

One Python interface to several temporary mail services.

```python
import tempmail_sdk

with tempmail_sdk.create_inbox() as inbox:  # uses the first service that works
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
| `DuckMail` | `duckmail` | Only you | Yes | Yes | Messages and inbox |
| `DropMail` | `dropmail` | Only you | Yes | Yes | No |
| `MailTM` | `mailtm` | Only you | Yes | Yes | Messages and inbox |
| `MailGW` | `mailgw` | Only you | Yes | Yes | Messages and inbox |
| `TempTF` | `temptf` | Anyone who knows the address | Yes | Yes | No |

In December 2026, mail.tm was offering no domains and mail.gw was unreachable. Until they
recover, creating an inbox there raises `NoDomainsAvailable` or `ProviderUnavailable`.

`TempTF` gives out aliases such as `someone+x7k2@gmail.com` on Gmail, Outlook and Hotmail, and plain
`high.edu.pl` addresses by default. It picks the name for you, so `create_inbox("some-name")` raises
`UnsupportedFeature`.

`DropMail` also picks the name for you. It deletes an inbox's mail 10 minutes after you last checked it. A
saved inbox still works after that, but mail that arrived in the meantime is lost. It requests an access
token by itself, but wants a captcha after a few of those, so a program that starts often should get a free
one at https://dropmail.me/api/ and pass `DropMail(token="af_...")`.

Services delete mail quickly (Guerrilla Mail keeps it for an hour, DuckMail for a day) and can disappear
altogether. Don't use a temporary address for an account you would mind losing.

## Usage

### Creating an inbox

```python
tempmail_sdk.create_inbox()  # any provider that works
tempmail_sdk.create_inbox(provider="temptf")  # this one only
tempmail_sdk.create_inbox(provider=["temptf", "guerrillamail"])  # these, in this order
tempmail_sdk.create_inbox("some-name", domain="grr.la")  # whichever provider offers that
```

Names are random and hard to guess unless you choose one. Without `provider`, this tries providers with
private inboxes first, but it may end up on one where anyone who knows the address can read the mail.
`inbox.is_public` tells you, and `inbox.provider.name` says which provider it is.

Editors such as VS Code suggest the provider names as you type.

To list a provider's domains, or open several inboxes over one connection, use its class:

```python
with tempmail_sdk.GuerrillaMail() as mail:
    print(mail.domains())
    first, second = mail.create_inbox(), mail.create_inbox()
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
saved = inbox.to_dict()  # JSON-friendly; may contain a password or token
inbox = mail.restore(saved)  # needs the same provider: PROVIDERS[saved["provider"]]()
```

With `DuckMail`, `MailTM` and `MailGW` you can also open an existing account: `mail.login(address, password)`.

### Proxies

```python
tempmail_sdk.create_inbox(proxy="http://user:pass@host:8080")
tempmail_sdk.create_inbox(proxy=["socks5://first:1080", "http://second:8080"])  # tried in this order
```

Everything goes through the proxy: creating the inbox, reading mail and downloading attachments. With
several, an inbox stays on one until it fails, then moves to the next. It never falls back to a direct
connection. Being rate limited or refused by a service does not count as the proxy failing.

`inbox.provider.proxy` is the one in use, so you can sign up somewhere through the same proxy:

```python
with tempmail_sdk.create_inbox(proxy=proxies) as inbox, httpx.Client(proxy=inbox.provider.proxy) as site:
    site.post("https://example.com/signup", data={"email": inbox.address})
    print(inbox.wait_for_message().codes)
```

Maildrop connects only when you first read the inbox, so until then its proxy has not been tried.

Saved inboxes do not include the proxy, so pass one again when reopening, the same or another:
`GuerrillaMail(proxy=...).restore(saved)`. Without `proxy`, the `HTTPS_PROXY` and `ALL_PROXY` environment
variables are used if set.

### Options and errors

```python
tempmail_sdk.create_inbox(proxy="http://user:pass@host:8080", timeout=10, retries=2)
```

The provider classes take the same options. [Proxies](#proxies) has more on `proxy`.

Every error derives from `TempMailError`. The ones worth handling are `ProviderUnavailable`
(which includes `RateLimited` and `NoDomainsAvailable`), `InvalidAddress`, `AuthError`,
`MessageNotFound`, `UnsupportedFeature` and `WaitTimeout`.

## Command line

```bash
tempmail new --wait                    # create an inbox and print the first message
tempmail new --save inbox.json         # keep it for later
tempmail open inbox.json
tempmail domains --provider guerrillamail
tempmail new --proxy http://host:8080  # repeat --proxy to give others to try if it fails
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
