# tempmail-sdk

One Python interface to several temporary mail services.

```bash
pip install tempmail-sdk  # Python 3.10+; use "tempmail-sdk[socks]" for SOCKS proxies
```

```python
import tempmail_sdk

with tempmail_sdk.create_inbox() as inbox:  # uses the first service that works
    print(inbox.address)

    message = inbox.wait_for_message(timeout=120)
    print(message.subject, message.codes, message.links)
```

## Providers

| Class | Name | Inbox | Choose the domain | Delete |
|---|---|---|---|---|
| `GuerrillaMail` | `guerrillamail` | Public | Yes | Messages |
| `Maildrop` | `maildrop` | Public | No | Messages |
| `TempTF` | `temptf` | Public | Yes | No |
| `DropMail` | `dropmail` | Private | Yes | No |
| `DuckMail` | `duckmail` | Private | Yes | Messages and inbox |
| `MailTM` | `mailtm` | Private | Yes | Messages and inbox |
| `MailGW` | `mailgw` | Private | Yes | Messages and inbox |

Anyone who knows the address can read a public inbox. All providers support attachments.

- **TempTF** gives out `high.edu.pl` addresses by default, or Gmail, Outlook and Hotmail aliases. It picks
  the name for you.
- **DropMail** also picks the name, and deletes mail 10 minutes after you last checked it. If you create
  inboxes often, pass a [free token](https://dropmail.me/api/) to avoid its captcha: `DropMail(token="af_...")`.
- **MailTM** and **MailGW** were not working in December 2026.

Services delete mail quickly and can disappear, so don't use these addresses for accounts you want to keep.

## Usage

### Create an inbox

```python
tempmail_sdk.create_inbox()  # any provider, private ones first
tempmail_sdk.create_inbox(provider=["temptf", "guerrillamail"])  # only these, in this order
tempmail_sdk.create_inbox("some-name", domain="grr.la")  # whichever provider offers that

with tempmail_sdk.GuerrillaMail() as mail:  # one provider, several inboxes
    print(mail.domains())
    first, second = mail.create_inbox(), mail.create_inbox()
```

`inbox.is_public` tells you whether others can read it. If a site blocks one domain, try another.

### Read mail

```python
for summary in inbox.messages():  # newest first
    message = inbox.get(summary)
    message.text, message.html, message.links
    message.codes  # likely verification codes, best guess first
    message.find(r"token=(\w+)")  # your own pattern
    [attachment.read() for attachment in message.attachments]

inbox.wait_for_message(subject="verify", sender="example.com", timeout=60)
inbox.wait_for_message(match=lambda message: message.codes)
```

`wait_for_message` returns the oldest match it has not returned before, or raises `WaitTimeout`.

### Save and reopen

```python
saved = inbox.to_dict()  # JSON-friendly; may contain a password or token
inbox = tempmail_sdk.PROVIDERS[saved["provider"]]().restore(saved)
```

`DuckMail`, `MailTM` and `MailGW` can also open an existing account with `login(address, password)`.

### Proxies

```python
tempmail_sdk.create_inbox(proxy="http://user:pass@host:8080")
tempmail_sdk.create_inbox(proxy=["socks5://first:1080", "http://second:8080"])  # next one if one fails
```

All traffic uses the proxy, with no fallback to a direct connection. `inbox.provider.proxy` is the one in
use. Saved inboxes don't include it, so pass it again when reopening. Without `proxy`, `HTTPS_PROXY` and
`ALL_PROXY` are used if set.

### Options and errors

`create_inbox` and the provider classes also take `timeout` and `retries`. Every error derives from
`TempMailError`; the main ones are `ProviderUnavailable` (includes `RateLimited` and `NoDomainsAvailable`),
`InvalidAddress`, `AuthError`, `MessageNotFound`, `UnsupportedFeature` and `WaitTimeout`.

## Command line

```bash
tempmail new --wait             # create an inbox and print the first message
tempmail new --save inbox.json  # keep it for later
tempmail open inbox.json
tempmail domains --provider guerrillamail
```

## Upgrading from 1.x

2.0 is a rewrite. `mail_tm.Account()` is now `tempmail_sdk.MailTM().create_inbox()`, and
`Account(address, password)` is `MailTM().login(address, password)`. To stay on the old version, pin
`tempmail-sdk==1.1`.

## Development

```bash
pip install -e . mypy pytest ruff
pytest          # simulated services
pytest -m live  # the real ones
```

To add a provider, subclass `Provider` and register it in `providers/__init__.py`. `providers/maildrop.py`
is the simplest example.

## Credits

Began as a fork of [mail_gw](https://github.com/yxzlwz/mail_gw) by [yxzlwz](https://github.com/yxzlwz).
MIT licensed.
