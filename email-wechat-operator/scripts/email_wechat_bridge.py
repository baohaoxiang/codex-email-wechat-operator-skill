from __future__ import annotations

import argparse
import email
import html
import imaplib
import json
import logging
import os
import re
import shlex
import smtplib
import subprocess
import time
from dataclasses import dataclass
from email.header import decode_header, make_header
from email.message import EmailMessage, Message
from email.utils import getaddresses, parsedate_to_datetime
from pathlib import Path
from typing import Iterable

import requests
from dotenv import load_dotenv


ROOT_DIR = Path(__file__).resolve().parents[1]
STATE_DIR = ROOT_DIR / "state"
SEEN_UIDS_PATH = STATE_DIR / "seen_uids.json"
FAILED_COMMANDS_PATH = STATE_DIR / "failed_mobile_commands.log"


@dataclass(frozen=True)
class Config:
    imap_host: str
    imap_port: int
    imap_username: str
    imap_password: str
    mailbox: str
    poll_seconds: int
    max_emails_per_poll: int
    preview_chars: int
    subject_allowlist: tuple[str, ...]
    from_allowlist: tuple[str, ...]
    push_provider: str
    serverchan_sendkey: str
    pushplus_token: str
    wecom_webhook_url: str
    custom_webhook_url: str
    hermes_command: str
    hermes_target: str
    smtp_host: str
    smtp_port: int
    smtp_username: str
    smtp_password: str
    smtp_from: str
    smtp_use_ssl: bool
    smtp_use_starttls: bool
    enable_mobile_commands: bool
    mobile_commands_path: Path


@dataclass(frozen=True)
class MailSummary:
    uid: str
    subject: str
    sender: str
    date: str
    preview: str


@dataclass(frozen=True)
class ReplyTarget:
    uid: str
    subject: str
    recipient: str
    message_id: str
    references: str


def split_keywords(value: str) -> tuple[str, ...]:
    return tuple(item.strip().lower() for item in value.split(",") if item.strip())


def env_int(name: str, default: int) -> int:
    value = os.getenv(name, "").strip()
    if not value:
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc


def env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name, "").strip().lower()
    if not value:
        return default
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be a boolean")


def env_path(name: str, default: Path) -> Path:
    value = os.getenv(name, "").strip()
    if not value:
        return default
    path = Path(value).expanduser()
    if path.is_absolute():
        return path
    return ROOT_DIR / path


def load_config() -> Config:
    load_dotenv(ROOT_DIR / ".env")
    config = Config(
        imap_host=os.getenv("IMAP_HOST", "").strip(),
        imap_port=env_int("IMAP_PORT", 993),
        imap_username=os.getenv("IMAP_USERNAME", "").strip(),
        imap_password=os.getenv("IMAP_PASSWORD", "").strip(),
        mailbox=os.getenv("MAILBOX", "INBOX").strip() or "INBOX",
        poll_seconds=env_int("POLL_SECONDS", 60),
        max_emails_per_poll=env_int("MAX_EMAILS_PER_POLL", 5),
        preview_chars=env_int("PREVIEW_CHARS", 300),
        subject_allowlist=split_keywords(os.getenv("SUBJECT_ALLOWLIST", "")),
        from_allowlist=split_keywords(os.getenv("FROM_ALLOWLIST", "")),
        push_provider=os.getenv("PUSH_PROVIDER", "serverchan").strip().lower(),
        serverchan_sendkey=os.getenv("SERVERCHAN_SENDKEY", "").strip(),
        pushplus_token=os.getenv("PUSHPLUS_TOKEN", "").strip(),
        wecom_webhook_url=os.getenv("WECOM_WEBHOOK_URL", "").strip(),
        custom_webhook_url=os.getenv("CUSTOM_WEBHOOK_URL", "").strip(),
        hermes_command=os.getenv("HERMES_COMMAND", "wsl hermes").strip() or "wsl hermes",
        hermes_target=os.getenv("HERMES_TARGET", "weixin").strip() or "weixin",
        smtp_host=os.getenv("SMTP_HOST", "").strip(),
        smtp_port=env_int("SMTP_PORT", 465),
        smtp_username=os.getenv("SMTP_USERNAME", "").strip(),
        smtp_password=os.getenv("SMTP_PASSWORD", "").strip(),
        smtp_from=os.getenv("SMTP_FROM", "").strip(),
        smtp_use_ssl=env_bool("SMTP_USE_SSL", True),
        smtp_use_starttls=env_bool("SMTP_USE_STARTTLS", False),
        enable_mobile_commands=env_bool("ENABLE_MOBILE_COMMANDS", False),
        mobile_commands_path=env_path("MOBILE_COMMANDS_PATH", STATE_DIR / "mobile_commands.txt"),
    )
    validate_config(config)
    return config


def validate_config(config: Config) -> None:
    required = {
        "IMAP_HOST": config.imap_host,
        "IMAP_USERNAME": config.imap_username,
        "IMAP_PASSWORD": config.imap_password,
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise ValueError(f"Missing required config: {', '.join(missing)}")

    provider_requirements = {
        "serverchan": ("SERVERCHAN_SENDKEY", config.serverchan_sendkey),
        "pushplus": ("PUSHPLUS_TOKEN", config.pushplus_token),
        "wecom": ("WECOM_WEBHOOK_URL", config.wecom_webhook_url),
        "custom": ("CUSTOM_WEBHOOK_URL", config.custom_webhook_url),
        "hermes": ("HERMES_COMMAND", config.hermes_command),
    }
    if config.push_provider not in provider_requirements:
        raise ValueError("PUSH_PROVIDER must be serverchan, pushplus, wecom, hermes, or custom")
    env_name, value = provider_requirements[config.push_provider]
    if not value:
        raise ValueError(f"Missing required config for {config.push_provider}: {env_name}")


def load_seen_uids() -> set[str]:
    if not SEEN_UIDS_PATH.exists():
        return set()
    try:
        with SEEN_UIDS_PATH.open("r", encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, json.JSONDecodeError):
        logging.warning("State file is unreadable; starting with an empty seen UID set")
        return set()
    if not isinstance(data, list):
        return set()
    return {str(item) for item in data}


def save_seen_uids(seen_uids: Iterable[str]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    ordered = sorted(set(seen_uids), key=lambda item: int(item) if item.isdigit() else item)
    with SEEN_UIDS_PATH.open("w", encoding="utf-8") as file:
        json.dump(ordered, file, ensure_ascii=False, indent=2)


def decode_mime_header(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except (LookupError, UnicodeDecodeError, email.errors.HeaderParseError):
        return value


def clean_text(value: str) -> str:
    without_tags = re.sub(r"<[^>]+>", " ", value)
    unescaped = html.unescape(without_tags)
    return re.sub(r"\s+", " ", unescaped).strip()


def payload_to_text(part: Message) -> str:
    payload = part.get_payload(decode=True)
    if not payload:
        return ""
    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, errors="replace")
    except LookupError:
        return payload.decode("utf-8", errors="replace")


def extract_body(message: Message) -> str:
    plain_parts: list[str] = []
    html_parts: list[str] = []

    if message.is_multipart():
        for part in message.walk():
            content_disposition = part.get_content_disposition()
            if content_disposition == "attachment":
                continue
            content_type = part.get_content_type()
            if content_type == "text/plain":
                plain_parts.append(payload_to_text(part))
            elif content_type == "text/html":
                html_parts.append(clean_text(payload_to_text(part)))
    else:
        content_type = message.get_content_type()
        text = payload_to_text(message)
        if content_type == "text/html":
            html_parts.append(clean_text(text))
        else:
            plain_parts.append(text)

    body = "\n".join(part.strip() for part in plain_parts if part.strip())
    if not body:
        body = "\n".join(part.strip() for part in html_parts if part.strip())
    return clean_text(body)


def format_date(value: str | None) -> str:
    if not value:
        return ""
    try:
        return parsedate_to_datetime(value).strftime("%Y-%m-%d %H:%M:%S %z")
    except (TypeError, ValueError):
        return value


def should_forward(summary: MailSummary, config: Config) -> bool:
    subject = summary.subject.lower()
    sender = summary.sender.lower()
    if config.subject_allowlist and not any(word in subject for word in config.subject_allowlist):
        return False
    if config.from_allowlist and not any(word in sender for word in config.from_allowlist):
        return False
    return True


def parse_mail(uid: str, raw_message: bytes, config: Config) -> MailSummary:
    message = email.message_from_bytes(raw_message)
    body = extract_body(message)
    preview = body[: config.preview_chars].strip() if config.preview_chars > 0 else ""
    return MailSummary(
        uid=uid,
        subject=decode_mime_header(message.get("Subject")) or "(无主题)",
        sender=decode_mime_header(message.get("From")) or "(未知发件人)",
        date=format_date(message.get("Date")),
        preview=preview,
    )


def reply_target_from_message(uid: str, raw_message: bytes) -> ReplyTarget:
    message = email.message_from_bytes(raw_message)
    subject = decode_mime_header(message.get("Subject")) or "(无主题)"
    reply_to = decode_mime_header(message.get("Reply-To"))
    sender = decode_mime_header(message.get("From"))
    recipient = first_email_address(reply_to or sender)
    if not recipient:
        raise RuntimeError(f"Cannot find a reply address for UID {uid}")
    return ReplyTarget(
        uid=uid,
        subject=subject,
        recipient=recipient,
        message_id=(message.get("Message-ID") or "").strip(),
        references=(message.get("References") or "").strip(),
    )


def first_email_address(value: str | None) -> str:
    if not value:
        return ""
    addresses = getaddresses([value])
    for _, address in addresses:
        if address:
            return address
    return value.strip()


def fetch_new_mail(config: Config, seen_uids: set[str]) -> list[MailSummary]:
    with imaplib.IMAP4_SSL(config.imap_host, config.imap_port) as client:
        client.login(config.imap_username, config.imap_password)
        status, _ = client.select(config.mailbox, readonly=True)
        if status != "OK":
            raise RuntimeError(f"Failed to open mailbox: {config.mailbox}")

        status, search_data = client.uid("search", None, "ALL")
        if status != "OK" or not search_data:
            raise RuntimeError("Failed to search mailbox")

        all_uids = search_data[0].decode("ascii", errors="ignore").split()
        new_uids = [uid for uid in all_uids if uid not in seen_uids]
        new_uids = new_uids[-config.max_emails_per_poll :]

        summaries: list[MailSummary] = []
        for uid in new_uids:
            status, fetch_data = client.uid("fetch", uid, "(RFC822)")
            if status != "OK" or not fetch_data:
                logging.warning("Failed to fetch a message by UID %s", uid)
                continue
            raw_message = next((item[1] for item in fetch_data if isinstance(item, tuple)), None)
            if not raw_message:
                continue
            summary = parse_mail(uid, raw_message, config)
            if should_forward(summary, config):
                summaries.append(summary)
            else:
                logging.info("Skipped UID %s because it did not match filters", uid)
                seen_uids.add(uid)
        return summaries


def fetch_raw_mail_by_uid(config: Config, uid: str) -> bytes:
    with imaplib.IMAP4_SSL(config.imap_host, config.imap_port) as client:
        client.login(config.imap_username, config.imap_password)
        status, _ = client.select(config.mailbox, readonly=True)
        if status != "OK":
            raise RuntimeError(f"Failed to open mailbox: {config.mailbox}")

        status, fetch_data = client.uid("fetch", uid, "(RFC822)")
        if status != "OK" or not fetch_data:
            raise RuntimeError(f"Failed to fetch mail UID {uid}")
        raw_message = next((item[1] for item in fetch_data if isinstance(item, tuple)), None)
        if not raw_message:
            raise RuntimeError(f"Mail UID {uid} has no RFC822 payload")
        return raw_message


def markdown_for(summary: MailSummary) -> str:
    lines = [
        f"邮件UID：{summary.uid}",
        f"发件人：{summary.sender}",
        f"时间：{summary.date or '(未知时间)'}",
        f"主题：{summary.subject}",
        "",
        f"手机回复指令：回复 {summary.uid}: 你的回复内容",
    ]
    if summary.preview:
        lines.extend(["", summary.preview])
    return "\n".join(lines)


def reply_subject(subject: str) -> str:
    if re.match(r"^\s*re\s*:", subject, flags=re.IGNORECASE):
        return subject
    return f"Re: {subject}"


def validate_reply_config(config: Config) -> None:
    required = {
        "SMTP_HOST": config.smtp_host,
        "SMTP_USERNAME": config.smtp_username,
        "SMTP_PASSWORD": config.smtp_password,
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise ValueError(f"Missing required SMTP config for replying: {', '.join(missing)}")
    if config.smtp_use_ssl and config.smtp_use_starttls:
        raise ValueError("SMTP_USE_SSL and SMTP_USE_STARTTLS cannot both be true")


def build_reply_message(config: Config, target: ReplyTarget, body: str) -> EmailMessage:
    sender = config.smtp_from or config.smtp_username
    message = EmailMessage()
    message["From"] = sender
    message["To"] = target.recipient
    message["Subject"] = reply_subject(target.subject)
    if target.message_id:
        message["In-Reply-To"] = target.message_id
        references = f"{target.references} {target.message_id}".strip()
        message["References"] = references
    message.set_content(body)
    return message


def send_reply(config: Config, target: ReplyTarget, body: str, dry_run: bool = False) -> None:
    message = build_reply_message(config, target, body)
    if dry_run:
        logging.info("Dry run reply UID %s to %s with subject %s", target.uid, target.recipient, message["Subject"])
        return

    validate_reply_config(config)
    if config.smtp_use_ssl:
        with smtplib.SMTP_SSL(config.smtp_host, config.smtp_port, timeout=30) as client:
            client.login(config.smtp_username, config.smtp_password)
            client.send_message(message)
    else:
        with smtplib.SMTP(config.smtp_host, config.smtp_port, timeout=30) as client:
            if config.smtp_use_starttls:
                client.starttls()
            client.login(config.smtp_username, config.smtp_password)
            client.send_message(message)
    logging.info("Sent reply for UID %s to %s", target.uid, target.recipient)


def parse_reply_command(command: str) -> tuple[str, str]:
    text = command.strip()
    patterns = [
        r"^回复\s+(\S+)\s*[:：]\s*(.+)$",
        r"^reply\s+(\S+)\s*[:：]\s*(.+)$",
    ]
    for pattern in patterns:
        match = re.match(pattern, text, flags=re.IGNORECASE | re.DOTALL)
        if match:
            uid = match.group(1).strip()
            body = match.group(2).strip()
            if uid and body:
                return uid, body
    raise ValueError('Reply command must look like: 回复 123: 你的回复内容')


def reply_from_command(config: Config, command: str, dry_run: bool = False) -> None:
    uid, body = parse_reply_command(command)
    raw_message = fetch_raw_mail_by_uid(config, uid)
    target = reply_target_from_message(uid, raw_message)
    send_reply(config, target, body, dry_run=dry_run)


def process_mobile_command_file(config: Config, dry_run: bool = False) -> int:
    path = config.mobile_commands_path
    if not path.exists():
        return 0

    lines = path.read_text(encoding="utf-8").splitlines()
    pending: list[str] = []
    processed = 0
    failed: list[str] = []

    for line in lines:
        command = line.strip()
        if not command or command.startswith("#"):
            continue
        try:
            reply_from_command(config, command, dry_run=dry_run)
        except ValueError as exc:
            logging.error("Dropped invalid mobile command: %s", exc)
            failed.append(f"{time.strftime('%Y-%m-%d %H:%M:%S')} invalid: {exc}\n")
        except Exception as exc:
            logging.error("Mobile command failed and will be retried: %s", exc)
            pending.append(command)
        else:
            processed += 1

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(pending) + ("\n" if pending else ""), encoding="utf-8")
    if failed:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        with FAILED_COMMANDS_PATH.open("a", encoding="utf-8") as file:
            file.writelines(failed)
    return processed


def push_serverchan(summary: MailSummary, config: Config) -> None:
    url = f"https://sctapi.ftqq.com/{config.serverchan_sendkey}.send"
    response = requests.post(
        url,
        data={"title": f"新邮件：{summary.subject}", "desp": markdown_for(summary)},
        timeout=15,
    )
    response.raise_for_status()


def push_pushplus(summary: MailSummary, config: Config) -> None:
    response = requests.post(
        "https://www.pushplus.plus/send",
        json={
            "token": config.pushplus_token,
            "title": f"新邮件：{summary.subject}",
            "content": markdown_for(summary),
            "template": "markdown",
        },
        timeout=15,
    )
    response.raise_for_status()


def push_wecom(summary: MailSummary, config: Config) -> None:
    response = requests.post(
        config.wecom_webhook_url,
        json={"msgtype": "markdown", "markdown": {"content": markdown_for(summary)}},
        timeout=15,
    )
    response.raise_for_status()


def push_custom(summary: MailSummary, config: Config) -> None:
    response = requests.post(
        config.custom_webhook_url,
        json={
            "title": f"新邮件：{summary.subject}",
            "subject": summary.subject,
            "from": summary.sender,
            "date": summary.date,
            "preview": summary.preview,
            "uid": summary.uid,
        },
        timeout=15,
    )
    response.raise_for_status()


def push_hermes(summary: MailSummary, config: Config) -> None:
    command = shlex.split(config.hermes_command, posix=os.name != "nt")
    result = subprocess.run(
        [
            *command,
            "send",
            "--to",
            config.hermes_target,
            "--subject",
            f"新邮件：{summary.subject}",
            markdown_for(summary),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"Hermes send failed: {detail}")


def push_summary(summary: MailSummary, config: Config) -> None:
    if config.push_provider == "serverchan":
        push_serverchan(summary, config)
    elif config.push_provider == "pushplus":
        push_pushplus(summary, config)
    elif config.push_provider == "wecom":
        push_wecom(summary, config)
    elif config.push_provider == "custom":
        push_custom(summary, config)
    elif config.push_provider == "hermes":
        push_hermes(summary, config)
    else:
        raise ValueError(f"Unsupported provider: {config.push_provider}")


def run_once(config: Config) -> int:
    seen_uids = load_seen_uids()
    summaries = fetch_new_mail(config, seen_uids)
    if not summaries:
        logging.info("No new mail to push")
        return 0

    pushed = 0
    for summary in summaries:
        push_summary(summary, config)
        seen_uids.add(summary.uid)
        pushed += 1
        logging.info("Pushed UID %s: %s", summary.uid, summary.subject)
    save_seen_uids(seen_uids)
    return pushed


def run_poll_cycle(config: Config) -> tuple[int, int]:
    pushed = run_once(config)
    processed_commands = 0
    if config.enable_mobile_commands:
        processed_commands = process_mobile_command_file(config)
    return pushed, processed_commands


def main() -> None:
    parser = argparse.ArgumentParser(description="Forward new email summaries to a WeChat push channel.")
    parser.add_argument("--once", action="store_true", help="check once and exit")
    parser.add_argument(
        "--reply-command",
        help='send a reply from a mobile-style command, for example: "回复 123: 好的，我收到"',
    )
    parser.add_argument(
        "--process-command-file",
        action="store_true",
        help="process queued mobile commands from MOBILE_COMMANDS_PATH once and exit",
    )
    parser.add_argument("--dry-run", action="store_true", help="parse and build replies without sending email")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config()

    if args.reply_command:
        reply_from_command(config, args.reply_command, dry_run=args.dry_run)
        logging.info("Done; reply command processed")
        return

    if args.process_command_file:
        processed = process_mobile_command_file(config, dry_run=args.dry_run)
        logging.info("Done; processed %s mobile command(s)", processed)
        return

    if args.once:
        pushed, processed = run_poll_cycle(config)
        logging.info("Done; pushed %s message(s)", pushed)
        if config.enable_mobile_commands:
            logging.info("Done; processed %s mobile command(s)", processed)
        return

    while True:
        try:
            pushed, processed = run_poll_cycle(config)
            logging.info("Poll finished; pushed %s message(s)", pushed)
            if config.enable_mobile_commands:
                logging.info("Poll finished; processed %s mobile command(s)", processed)
        except Exception as exc:
            logging.error("Poll failed: %s", exc)
        time.sleep(config.poll_seconds)


if __name__ == "__main__":
    main()
