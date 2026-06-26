# Codex Email WeChat Operator Skill

`email-wechat-operator` is a Codex skill for building a local, privacy-first email bridge:

- Poll new mail over IMAP in read-only mode.
- Push short email summaries to WeChat-style channels such as Hermes, ServerChan, pushplus, WeCom, or a custom webhook.
- Include a stable mail UID in each alert.
- Send SMTP replies from mobile text commands such as `回复 123: 好的，我收到。`.

The skill is designed to keep secrets in local `.env` files and avoid logging full email bodies or credentials.

## Install

Clone this repository, then copy the skill folder into your Codex skills directory:

```powershell
git clone https://github.com/<your-username>/codex-email-wechat-operator-skill.git
Copy-Item -Recurse .\codex-email-wechat-operator-skill\email-wechat-operator $env:USERPROFILE\.codex\skills\
```

Restart Codex if the skill does not appear immediately.

## Use

Ask Codex:

```text
Use $email-wechat-operator to set up email alerts and mobile reply commands.
```

The skill will guide Codex to create a minimal Python project using the bundled bridge script, requirements template, and `.env` template.

## Safety Notes

- Do not commit `.env`, `state/`, real mailbox addresses, authorization codes, or webhook tokens.
- Test replies with `--dry-run` before sending real email.
- Prefer mailbox app passwords or client authorization codes instead of web-login passwords.
- Personal WeChat does not provide a stable official private-chat API; use a verified bridge or push provider.

## Repository Contents

```text
email-wechat-operator/
├── SKILL.md
├── agents/
│   └── openai.yaml
├── assets/
│   ├── env.example
│   └── requirements.txt
├── references/
│   └── provider-config.md
└── scripts/
    └── email_wechat_bridge.py
```

## License

MIT
