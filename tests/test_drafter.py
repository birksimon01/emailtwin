import config
from corpus import ReplyPair
from drafter import IncomingEmail, _strip_fences, build_system, build_user_content


def _example() -> ReplyPair:
    return ReplyPair(
        incoming_from="ann@x.com",
        incoming_from_name="Ann",
        incoming_subject="Scheduling",
        incoming_body="Does Tuesday work?",
        reply_body="Tuesday works great — see you then.",
    )


def test_build_system_includes_style_guide(tmp_data):
    config.STYLE_GUIDE_PATH.write_text("## Voice\nShort and warm.", encoding="utf-8")
    system = build_system()
    assert len(system) == 1
    assert "Short and warm." in system[0]["text"]
    assert system[0]["cache_control"] == {"type": "ephemeral"}
    # core drafting rules present
    assert "Output ONLY the body" in system[0]["text"]


def test_build_system_without_style_guide(tmp_data):
    system = build_system()
    assert "No style guide built yet" in system[0]["text"]


def test_build_user_content_marks_same_sender(tmp_data):
    incoming = IncomingEmail(
        sender="ann@x.com", sender_name="Ann",
        subject="Another question", body="Can we move it to Wednesday?",
    )
    content = build_user_content(incoming, [_example()], instruction=None)
    assert "SAME SENDER" in content
    assert "Tuesday works great" in content
    assert "Can we move it to Wednesday?" in content


def test_build_user_content_includes_thread_and_instruction(tmp_data):
    incoming = IncomingEmail(
        sender="bob@x.com", subject="Follow-up", body="Any update?",
        thread_context=["From Bob:\nOriginal ask about the report."],
    )
    content = build_user_content(
        incoming, [], instruction="politely say it needs another week"
    )
    assert "Earlier messages in this thread" in content
    assert "Original ask about the report." in content
    assert "politely say it needs another week" in content
    assert "SAME SENDER" not in content


def test_strip_fences():
    assert _strip_fences("plain text") == "plain text"
    assert _strip_fences("```\nhello\n```") == "hello"
    assert _strip_fences("```text\nhello there\n```") == "hello there"
