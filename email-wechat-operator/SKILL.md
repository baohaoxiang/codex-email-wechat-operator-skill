---
name: email-wechat-operator
description: >
  Build, configure, debug, or extend a local email-to-WeChat/Hermes bridge that polls IMAP mail,
  pushes new-email summaries to WeChat-style channels, and sends SMTP email replies from mobile
  text commands such as "回复 UID: 内容". Use when the user mentions 邮箱, 微信操作邮箱, 手机指令回复邮件,
  Hermes email bridge, Server酱, pushplus, 企业微信机器人, IMAP, SMTP, or turning the email-WeChat
  project into a reusable automation.
---

# Email WeChat Operator

## Core Workflow

Use this skill to create or maintain a local, privacy-first bridge:

1. Poll email over IMAP in read-only mode.
2. Push a short new-mail summary to a WeChat-style channel.
3. Include a stable `邮件UID` and reply command hint in the pushed message.
4. Accept a mobile command such as `回复 123: 好的，我收到。`.
5. Fetch the original message by UID, prefer `Reply-To` over `From`, preserve thread headers, and send the reply over SMTP.

Always keep credentials in `.env`, never in source files or logs. Do not print full email bodies, passwords, tokens, or mobile command contents beyond what is necessary for diagnostics.

## Starting A Project

When the user wants a runnable project, create a minimal Python folder:

```text
email-wechat-bridge/
├── src/
│   └── email_wechat_bridge.py
├── .env.example
├── .gitignore
└── requirements.txt
```

Copy these bundled resources:

- `scripts/email_wechat_bridge.py` -> `src/email_wechat_bridge.py`
- `assets/env.example` -> `.env.example`
- `assets/requirements.txt` -> `requirements.txt`

Use a `.gitignore` that excludes `.env`, `state/`, `__pycache__/`, `*.py[cod]`, and `.venv/`.

## Configuration Steps

1. Copy `.env.example` to `.env`.
2. Fill IMAP fields for reading mail: `IMAP_HOST`, `IMAP_PORT`, `IMAP_USERNAME`, `IMAP_PASSWORD`, `MAILBOX`.
3. Choose one push provider: `hermes`, `serverchan`, `pushplus`, `wecom`, or `custom`.
4. Fill SMTP fields before enabling reply sending: `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_USE_SSL`, `SMTP_USE_STARTTLS`.
5. For command-file integration, set `ENABLE_MOBILE_COMMANDS=true` and make the phone/Hermes/webhook append one command per line to `MOBILE_COMMANDS_PATH`.

Read `references/provider-config.md` when configuring provider-specific IMAP, SMTP, or push-channel details.

## Verification

Use a staged verification order:

```powershell
py -m pip install -r requirements.txt
py -m py_compile src\email_wechat_bridge.py
py src\email_wechat_bridge.py --once
py src\email_wechat_bridge.py --reply-command "回复 123: 好的，我收到。" --dry-run
```

Only remove `--dry-run` after confirming:

- The UID exists in the configured mailbox.
- The recipient resolved from `Reply-To` or `From` is correct.
- SMTP settings use the mailbox provider's app password or authorization code.
- The user explicitly expects a real email to be sent.

For continuous operation:

```powershell
py src\email_wechat_bridge.py
```

## Mobile Command Contract

Accepted command formats:

```text
回复 123: 你的回复内容
reply 123: your reply body
```

Rules:

- Treat everything after the first `:` or `：` as the reply body.
- Do not require the phone channel itself to know SMTP credentials.
- Keep failed transient commands in the queue for retry.
- Drop invalid command formats into `state/failed_mobile_commands.log`.
- Do not auto-delete, move, or mark emails read; the bridge should remain read-only on IMAP.

## Common Fixes

- If `wsl hermes` fails with `hermes: command not found`, keep `PUSH_PROVIDER` on another channel or point `HERMES_COMMAND` to a verified executable. Do not claim Hermes sending is available until `hermes status` or an equivalent send-list command works.
- If PowerShell shows Chinese path or output mojibake, use UTF-8 reads and avoid hardcoded Chinese absolute paths inside scripts.
- If the first run pushes too many messages, reduce `MAX_EMAILS_PER_POLL` or add `SUBJECT_ALLOWLIST` / `FROM_ALLOWLIST`.
- If reply sending fails, test SMTP independently and verify the mailbox provider permits client SMTP with an app password.

## Delivery Checklist

Before finalizing work, report:

- Absolute path of the project or skill.
- Which files were created or changed.
- The exact verification commands run and their result.
- Whether any live email was sent.
- Any remaining external setup needed, especially real `.env` secrets or phone-to-file/Hermes routing.
