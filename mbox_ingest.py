"""Build the corpus from an mbox export (Google Takeout, Thunderbird, or any
client that exports mbox). Pairs each message you sent with the message it
was replying to via In-Reply-To / Message-ID threading.

Works for any account whose mail you can export — including the UTH mailbox
(Outlook -> export -> convert to mbox, or Thunderbird IMAP + ImportExportTools).
"""

import logging
import mailbox
from email.header import decode_header, make_header
from email.message import Message
from email.utils import parsedate_to_datetime

import config
from cleaning import (
    address_of,
    clean_incoming_body,
    clean_reply_body,
    display_name_of,
    html_to_text,
)
from corpus import ReplyPair

logger = logging.getLogger(__name__)


def _header(msg: Message, name: str) -> str:
    raw = msg.get(name, "")
    if not raw:
        return ""
    try:
        return str(make_header(decode_header(raw)))
    except Exception:
        return str(raw)


def _date_iso(msg: Message) -> str:
    try:
        return parsedate_to_datetime(msg.get("Date", "")).isoformat()
    except Exception:
        return ""


def extract_body(msg: Message) -> str:
    """Best-effort plain-text body from a MIME message."""
    plain, html = "", ""

    def decode(part: Message) -> str:
        payload = part.get_payload(decode=True)
        if payload is None:
            return ""
        charset = part.get_content_charset() or "utf-8"
        try:
            return payload.decode(charset, errors="replace")
        except LookupError:
            return payload.decode("utf-8", errors="replace")

    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_disposition() == "attachment":
                continue
            ctype = part.get_content_type()
            if ctype == "text/plain" and not plain:
                plain = decode(part)
            elif ctype == "text/html" and not html:
                html = decode(part)
    else:
        ctype = msg.get_content_type()
        if ctype == "text/html":
            html = decode(msg)
        else:
            plain = decode(msg)

    if plain.strip():
        return plain
    if html.strip():
        return html_to_text(html)
    return ""


def _is_mine(addr: str) -> bool:
    return addr in config.MY_ADDRESSES


def extract_pairs(mbox_path: str) -> list[ReplyPair]:
    """Scan an mbox and return (incoming -> my reply) pairs."""
    box = mailbox.mbox(mbox_path)
    logger.info("Indexing %s ...", mbox_path)

    by_message_id: dict[str, int] = {}
    my_reply_keys: list[int] = []

    for key, msg in box.iteritems():
        mid = (msg.get("Message-ID") or msg.get("Message-Id") or "").strip()
        if mid:
            by_message_id[mid] = key
        sender = address_of(_header(msg, "From"))
        if _is_mine(sender) and (msg.get("In-Reply-To") or "").strip():
            my_reply_keys.append(key)

    logger.info(
        "Indexed %d messages; %d are replies from me",
        len(by_message_id), len(my_reply_keys),
    )
    if not config.MY_ADDRESSES:
        logger.error("MY_ADDRESSES is empty — set it in .env before ingesting")
        return []

    pairs: list[ReplyPair] = []
    for key in my_reply_keys:
        try:
            reply = box[key]
            parent_key = by_message_id.get((reply.get("In-Reply-To") or "").strip())
            if parent_key is None:
                continue
            incoming = box[parent_key]
            incoming_sender = address_of(_header(incoming, "From"))
            if not incoming_sender or _is_mine(incoming_sender):
                continue

            pairs.append(ReplyPair(
                incoming_from=incoming_sender,
                incoming_from_name=display_name_of(_header(incoming, "From")),
                incoming_subject=_header(incoming, "Subject"),
                incoming_body=clean_incoming_body(extract_body(incoming)),
                incoming_date=_date_iso(incoming),
                reply_body=clean_reply_body(extract_body(reply)),
                reply_date=_date_iso(reply),
                my_address=address_of(_header(reply, "From")),
                source="mbox",
                reply_message_id=(reply.get("Message-ID") or "").strip(),
            ))
        except Exception as e:
            logger.warning("Skipping message %s: %s", key, e)

    logger.info("Extracted %d pairs from mbox", len(pairs))
    return pairs
