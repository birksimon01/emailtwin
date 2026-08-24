"""The daemon: poll the Gmail inbox, draft replies in my voice, file them as
Gmail drafts. It never sends anything — every draft waits in the Drafts
folder for human review.

Skip rules, in order:
  - latest message in the thread is from me (nothing awaiting a reply)
  - bulk mail (newsletters, notifications, no-reply senders)
  - I already drafted for this exact message (state file)
  - the thread has a draft I didn't create (don't stomp a human draft)
"""

import json
import logging
import time
from datetime import datetime, timezone

import claude_client
import config
import gmail_client
from cleaning import address_of, clean_incoming_body, display_name_of, is_bulk
from corpus import load_pairs
from drafter import IncomingEmail, draft_reply
from retrieval import Retriever

logger = logging.getLogger(__name__)


def load_state() -> dict:
    if config.STATE_PATH.exists():
        try:
            return json.loads(config.STATE_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            logger.warning("State file corrupt; starting fresh")
    return {}


def save_state(state: dict) -> None:
    config.STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.STATE_PATH.write_text(
        json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def _thread_needs_draft(
    thread: dict, state: dict, foreign_draft_threads: set[str]
) -> tuple[dict | None, str]:
    """Return (latest_incoming_message, reason_if_skipped)."""
    thread_id = thread.get("id", "")
    messages = sorted(
        thread.get("messages", []), key=lambda m: int(m.get("internalDate", 0))
    )
    if not messages:
        return None, "empty thread"

    latest = messages[-1]
    headers = gmail_client.headers_dict(latest)
    sender = address_of(headers.get("From", ""))

    if sender in config.MY_ADDRESSES:
        return None, "I replied last"
    if "DRAFT" in latest.get("labelIds", []):
        return None, "latest message is a draft"
    if is_bulk(headers, sender):
        return None, "bulk mail"

    recorded = state.get(thread_id, {})
    if recorded.get("last_msg_id") == latest.get("id"):
        return None, "already drafted for this message"
    if thread_id in foreign_draft_threads and thread_id not in state:
        return None, "thread has a draft I didn't create"

    return latest, ""


def _build_incoming(thread: dict, latest: dict) -> IncomingEmail:
    headers = gmail_client.headers_dict(latest)
    messages = sorted(
        thread.get("messages", []), key=lambda m: int(m.get("internalDate", 0))
    )
    earlier = [m for m in messages if m.get("id") != latest.get("id")][-3:]
    context = []
    for m in earlier:
        h = gmail_client.headers_dict(m)
        who = display_name_of(h.get("From", "")) or address_of(h.get("From", ""))
        body = clean_incoming_body(gmail_client.extract_body(m), max_chars=1500)
        context.append(f"From {who}:\n{body}")

    return IncomingEmail(
        sender=address_of(headers.get("From", "")),
        sender_name=display_name_of(headers.get("From", "")),
        subject=headers.get("Subject", ""),
        body=clean_incoming_body(gmail_client.extract_body(latest)),
        thread_context=context,
    )


def run_cycle(service=None, retriever: Retriever | None = None) -> int:
    """One poll: returns the number of drafts created."""
    service = service or gmail_client.build_service()
    if retriever is None:
        retriever = Retriever(load_pairs())

    query = f"in:inbox newer_than:{config.WATCH_WINDOW_DAYS}d"
    if config.WATCH_EXTRA_QUERY:
        query += " " + config.WATCH_EXTRA_QUERY

    thread_ids = gmail_client.list_thread_ids(service, query, limit=50)
    draft_threads = gmail_client.thread_ids_with_drafts(service)
    state = load_state()

    created = 0
    for thread_id in thread_ids:
        if created >= config.DRAFT_MAX_PER_CYCLE:
            logger.info("Hit DRAFT_MAX_PER_CYCLE (%d); stopping this cycle",
                        config.DRAFT_MAX_PER_CYCLE)
            break
        try:
            thread = gmail_client.get_thread(service, thread_id)
            latest, skip_reason = _thread_needs_draft(thread, state, draft_threads)
            if latest is None:
                logger.debug("Skip %s: %s", thread_id, skip_reason)
                continue

            incoming = _build_incoming(thread, latest)
            logger.info(
                "Drafting reply to %s (subject: %s)",
                incoming.sender, incoming.subject[:60],
            )
            headers = gmail_client.headers_dict(latest)

            try:
                body = draft_reply(incoming, retriever)
            except claude_client.DraftRefusedError as e:
                logger.warning("Model declined thread %s: %s", thread_id, e)
                state[thread_id] = {
                    "last_msg_id": latest.get("id"),
                    "refused": True,
                    "drafted_at": datetime.now(timezone.utc).isoformat(),
                }
                save_state(state)
                continue

            reply_to = headers.get("Reply-To") or headers.get("From", "")
            gmail_client.create_reply_draft(
                service,
                thread_id=thread_id,
                to=reply_to,
                subject=headers.get("Subject", ""),
                body_text=body,
                in_reply_to=headers.get("Message-ID", headers.get("Message-Id", "")),
                references=headers.get("References", ""),
            )
            state[thread_id] = {
                "last_msg_id": latest.get("id"),
                "drafted_at": datetime.now(timezone.utc).isoformat(),
            }
            save_state(state)
            created += 1
        except Exception as e:
            logger.error("Error on thread %s: %s", thread_id, e)

    logger.info("Cycle done: %d draft(s) created", created)
    return created


def run_watch(once: bool = False) -> None:
    """Poll forever (or once). Corpus and retriever reload every cycle so a
    re-ingest is picked up without restarting the daemon."""
    logger.info(
        "Watching inbox every %d min (window: %dd, max %d drafts/cycle)",
        config.POLL_INTERVAL_MINUTES, config.WATCH_WINDOW_DAYS,
        config.DRAFT_MAX_PER_CYCLE,
    )
    while True:
        try:
            run_cycle()
        except KeyboardInterrupt:
            raise
        except Exception as e:
            logger.error("Cycle failed: %s", e)
        if once:
            return
        try:
            time.sleep(config.POLL_INTERVAL_MINUTES * 60)
        except KeyboardInterrupt:
            logger.info("Stopped.")
            return
