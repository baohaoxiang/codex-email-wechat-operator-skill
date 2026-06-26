# Provider Configuration Reference

## Email Accounts

Use app passwords or client authorization codes. Do not use normal web-login passwords.

Common IMAP settings:

| Provider | IMAP host | IMAP port |
|---|---:|---:|
| QQ Mail | `imap.qq.com` | `993` |
| 163 Mail | `imap.163.com` | `993` |
| Gmail | `imap.gmail.com` | `993` |
| Outlook/Hotmail | `outlook.office365.com` | `993` |

Common SMTP patterns:

| Provider | SMTP host | Port | TLS mode |
|---|---:|---:|---|
| QQ Mail | `smtp.qq.com` | `465` | `SMTP_USE_SSL=true` |
| 163 Mail | `smtp.163.com` | `465` | `SMTP_USE_SSL=true` |
| Gmail | `smtp.gmail.com` | `587` | `SMTP_USE_STARTTLS=true` |
| Outlook/Hotmail | `smtp.office365.com` | `587` | `SMTP_USE_STARTTLS=true` |

Do not set both `SMTP_USE_SSL=true` and `SMTP_USE_STARTTLS=true`.

## Push Channels

Use one `PUSH_PROVIDER`:

- `hermes`: Calls a local Hermes CLI command. Verify it first with the user's actual environment.
- `serverchan`: Requires `SERVERCHAN_SENDKEY`.
- `pushplus`: Requires `PUSHPLUS_TOKEN`.
- `wecom`: Requires `WECOM_WEBHOOK_URL`.
- `custom`: Requires `CUSTOM_WEBHOOK_URL` accepting JSON payloads.

Personal WeChat has no stable official private-chat API. Prefer Server酱, pushplus, 企业微信机器人, a verified Hermes bridge, or a small trusted webhook.

## Phone-To-Command Integration

The bridge does not require the phone channel to send email directly. The phone side only needs to append text lines to `MOBILE_COMMANDS_PATH`, for example:

```text
回复 123: 好的，我收到，会尽快处理。
```

Then run either:

```powershell
py src\email_wechat_bridge.py --process-command-file --dry-run
py src\email_wechat_bridge.py --process-command-file
```

or set `ENABLE_MOBILE_COMMANDS=true` and run the normal polling loop:

```powershell
py src\email_wechat_bridge.py
```

## Privacy Boundary

The default bridge should push only:

- UID
- sender
- date
- subject
- a bounded preview
- a reply command example

Avoid logging complete message bodies, credentials, provider tokens, or full command queues.
