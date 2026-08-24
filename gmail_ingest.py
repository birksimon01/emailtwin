"""Build the corpus straight from Gmail: every reply you sent, paired with
the message it answered. No Takeout export needed.
"""

import logging
from datetime import datetime, timezone

import config
import gmail_client
from cleaning import (
    address_of,
    clean_incoming_body,
    clean_reply_body,
    display_name_of,
)
from corpus import ReplyPair

logger = logging.getLogger(__name__)


def _iso(internal_date_ms: str | int) -> str:
    try:
        return datetime.fromtimestamp(
            int(internal_date_ms) / 1000, tz=timezone.utc
        ).isoformat()
    except (ValueError, TypeError):
        return ""


def _is_mine(addr: str) -> bool:
    return addr in config.MY_ADDRESSES


def fetch_sent_pairs(service, limit: int = 2000) -> list[ReplyPair]:
    """Walk sent mail; for each reply, pair it with the message it answered."""
    sent_ids = gmail_client.list_message_ids(service, "in:sent", limit)
    logger.info("Found %d sent messages to examine", len(sent_ids))

    pairs: list[ReplyPair] = []
    thread_cache: dict[str, dict] = {}
    examined = 0

    for msg_id in sent_ids:
        examined += 1
        if examined % 100 == 0:
            logger.info(
                "  ...%d/%d examined, %d pairs so far",
                examined, len(sent_ids), len(pairs),
            )
        try:
            pair = _pair_for_sent_message(service, msg_id, thread_cache)
            if pair:
                pairs.append(pair)
        except Exception as e:  # keep going — one bad thread shouldn't stop a crawl
            logger.warning("Skipping sent message %s: %s", msg_id, e)

    logger.info("Extracted %d pairs from %d sent messages", len(pairs), examined)
    return pairs


def _pair_for_sent_message(
    service, msg_id: str, thread_cache: dict[str, dict]
) -> ReplyPair | None:
    msg = gmail_client.get_message(service, msg_id)
    headers = gmail_client.headers_dict(msg)

    if not headers.get("In-Reply-To"):
        return None  # not a reply

    thread_id = msg.get("threadId", "")
    if thread_id not in thread_cache:
        thread_cache[thread_id] = gmail_client.get_thread(service, thread_id)
    thread = thread_cache[thread_id]

    messages = sorted(
        thread.get("messages", []), key=lambda m: int(m.get("internalDate", 0))
    )
    my_index = next(
        (i for i, m in enumerate(messages) if m.get("id") == msg_id), None
    )
    if my_index is None or my_index == 0:
        return None

    # Walk backwards to the latest earlier message NOT from me.
    incoming = None
    for m in reversed(messages[:my_index]):
        sender = address_of(gmail_client.headers_dict(m).get("From", ""))
        if sender and not _is_mine(sender):
            incoming = m
            break
    if incoming is None:
        return None

    in_headers = gmail_client.headers_dict(incoming)
    return ReplyPair(
        incoming_from=address_of(in_headers.get("From", "")),
        incoming_from_name=display_name_of(in_headers.get("From", "")),
        incoming_subject=in_headers.get("Subject", ""),
        incoming_body=clean_incoming_body(gmail_client.extract_body(incoming)),
        incoming_date=_iso(incoming.get("internalDate", 0)),
        reply_body=clean_reply_body(gmail_client.extract_body(msg)),
        reply_date=_iso(msg.get("internalDate", 0)),
        my_address=address_of(headers.get("From", "")),
        source="gmail-api",
        reply_message_id=headers.get("Message-ID", headers.get("Message-Id", "")),
        thread_id=thread_id,
    )
