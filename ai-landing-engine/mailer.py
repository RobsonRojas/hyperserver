#!/usr/bin/env python3
"""Transactional SMTP mailer (stdlib only).

Reads SMTP configuration from environment variables and sends a single email.
Never prints message bodies/tokens to stdout/stderr. Exit codes: 0 success,
10 not configured, 11 invalid args, 12 delivery failure. No dependencies added.
"""
from __future__ import annotations

import argparse
import os
import smtplib
import sys
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr

SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
SMTP_PORT_STR = os.environ.get("SMTP_PORT", "587").strip() or "587"
SMTP_USERNAME = os.environ.get("SMTP_USERNAME", "").strip()
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "").strip()
SMTP_FROM_NAME = os.environ.get("SMTP_FROM_NAME", "").strip()
SMTP_FROM_EMAIL = os.environ.get("SMTP_FROM_EMAIL", "").strip()
SMTP_TLS = os.environ.get("SMTP_TLS", "starttls").strip().lower()
SMTP_USE_SSL = os.environ.get("SMTP_USE_SSL", "false").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)


ALLOWED_HEADERS = {"List-Unsubscribe", "List-Unsubscribe-Post"}


def is_configured() -> bool:
    return bool(SMTP_HOST and SMTP_FROM_EMAIL)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="SMTP mailer")
    p.add_argument("--to", required=True, help="recipient email")
    p.add_argument("--subject", required=True, help="subject")
    p.add_argument("--body", required=True, help="plain text body")
    p.add_argument("--header", action="append", default=[], help="extra header, only List-Unsubscribe and List-Unsubscribe-Post")
    return p.parse_args()


def main() -> int:
    try:
        args = parse_args()
    except SystemExit:
        return 11

    if not is_configured():
        return 10

    try:
        port = int(SMTP_PORT_STR)
    except ValueError:
        port = 587

    msg = MIMEMultipart()
    from_addr = (
        formataddr((SMTP_FROM_NAME, SMTP_FROM_EMAIL))
        if SMTP_FROM_NAME
        else SMTP_FROM_EMAIL
    )
    msg["From"] = from_addr
    msg["To"] = args.to
    msg["Subject"] = args.subject
    for raw in args.header:
        name, _, value = raw.partition(":")
        name, value = name.strip(), value.strip()
        if name in ALLOWED_HEADERS and value and "\r" not in value and "\n" not in value:
            msg[name] = value
    msg.attach(MIMEText(args.body, "plain", "utf-8"))

    try:
        if SMTP_USE_SSL:
            server = smtplib.SMTP_SSL(SMTP_HOST, port, timeout=10)
        else:
            server = smtplib.SMTP(SMTP_HOST, port, timeout=10)
            if SMTP_TLS == "starttls":
                server.starttls()
        if SMTP_USERNAME:
            server.login(SMTP_USERNAME, SMTP_PASSWORD)
        server.sendmail(SMTP_FROM_EMAIL, [args.to], msg.as_string())
        server.quit()
    except Exception:
        return 12

    return 0


if __name__ == "__main__":
    sys.exit(main())
