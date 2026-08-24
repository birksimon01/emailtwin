import base64

import config
import watcher


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode()


def _msg(msg_id: str, sender: str, subject: str, body: str,
         internal_date: int, extra_headers: dict | None = None,
         labels: list[str] | None = None) -> dict:
    headers = [
        {"name": "From", "value": sender},
        {"name": "Subject", "value": subject},
        {"name": "Message-ID", "value": f"<{msg_id}@x.com>"},
    ]
    for k, v in (extra_headers or {}).items():
        headers.append({"name": k, "value": v})
    return {
        "id": msg_id,
        "internalDate": str(internal_date),
        "labelIds": labels or ["INBOX"],
        "payload": {
            "mimeType": "text/plain",
            "headers": headers,
            "body": {"data": _b64(body)},
        },
    }


def _thread(thread_id: str, *messages: dict) -> dict:
    return {"id": thread_id, "messages": list(messages)}


def test_skips_when_i_replied_last(tmp_data):
    t = _thread(
        "t1",
        _msg("m1", "Jane <jane@x.com>", "Hi", "question?", 1),
        _msg("m2", "Me <me@example.com>", "Re: Hi", "answer.", 2),
    )
    latest, reason = watcher._thread_needs_draft(t, {}, set())
    assert latest is None
    assert reason == "I replied last"


def test_skips_bulk(tmp_data):
    t = _thread(
        "t2",
        _msg("m1", "News <no-reply@news.com>", "Digest", "stuff", 1),
    )
    latest, reason = watcher._thread_needs_draft(t, {}, set())
    assert latest is None
    assert reason == "bulk mail"


def test_skips_already_drafted_message(tmp_data):
    t = _thread("t3", _msg("m1", "Jane <jane@x.com>", "Hi", "question?", 1))
    state = {"t3": {"last_msg_id": "m1"}}
    latest, reason = watcher._thread_needs_draft(t, state, set())
    assert latest is None
    assert reason == "already drafted for this message"


def test_redrafts_when_new_message_arrives(tmp_data):
    t = _thread(
        "t3",
        _msg("m1", "Jane <jane@x.com>", "Hi", "question?", 1),
        _msg("m2", "Jane <jane@x.com>", "Re: Hi", "bumping this!", 2),
    )
    state = {"t3": {"last_msg_id": "m1"}}
    latest, reason = watcher._thread_needs_draft(t, state, set())
    assert latest is not None
    assert latest["id"] == "m2"


def test_skips_thread_with_foreign_draft(tmp_data):
    t = _thread("t4", _msg("m1", "Jane <jane@x.com>", "Hi", "question?", 1))
    latest, reason = watcher._thread_needs_draft(t, {}, {"t4"})
    assert latest is None
    assert reason == "thread has a draft I didn't create"


def test_fresh_thread_needs_draft(tmp_data):
    t = _thread("t5", _msg("m1", "Jane Doe <jane@x.com>", "Quick q", "When works?", 1))
    latest, reason = watcher._thread_needs_draft(t, {}, set())
    assert latest is not None
    assert reason == ""


def test_build_incoming_gathers_context(tmp_data):
    t = _thread(
        "t6",
        _msg("m1", "Jane Doe <jane@x.com>", "Plan", "First message.", 1),
        _msg("m2", "Me <me@example.com>", "Re: Plan", "My earlier answer.", 2),
        _msg("m3", "Jane Doe <jane@x.com>", "Re: Plan", "Latest question?", 3),
    )
    incoming = watcher._build_incoming(t, t["messages"][2])
    assert incoming.sender == "jane@x.com"
    assert incoming.sender_name == "Jane Doe"
    assert incoming.body == "Latest question?"
    assert len(incoming.thread_context) == 2
    assert "First message." in incoming.thread_context[0]
    assert "My earlier answer." in incoming.thread_context[1]


def test_state_roundtrip(tmp_data):
    watcher.save_state({"t1": {"last_msg_id": "m9"}})
    assert watcher.load_state() == {"t1": {"last_msg_id": "m9"}}


def test_load_state_missing_file(tmp_data):
    assert watcher.load_state() == {}
