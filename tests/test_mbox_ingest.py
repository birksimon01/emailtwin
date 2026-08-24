import mailbox
from email.message import EmailMessage

import mbox_ingest


def _make_mbox(path):
    box = mailbox.mbox(str(path))

    incoming = EmailMessage()
    incoming["From"] = "Jane Doe <jane@x.com>"
    incoming["To"] = "Me <me@example.com>"
    incoming["Subject"] = "Draft review"
    incoming["Message-ID"] = "<incoming1@x.com>"
    incoming["Date"] = "Mon, 05 Jan 2026 10:00:00 -0600"
    incoming.set_content("Could you review the draft by Friday?")
    box.add(incoming)

    reply = EmailMessage()
    reply["From"] = "Me <me@example.com>"
    reply["To"] = "Jane Doe <jane@x.com>"
    reply["Subject"] = "Re: Draft review"
    reply["Message-ID"] = "<reply1@example.com>"
    reply["In-Reply-To"] = "<incoming1@x.com>"
    reply["Date"] = "Mon, 05 Jan 2026 11:00:00 -0600"
    reply.set_content(
        "Absolutely — I'll have comments back to you Thursday.\n\n"
        "Best,\nSimon\n\n"
        "On Mon, Jan 5, 2026 at 10:00 AM Jane Doe <jane@x.com> wrote:\n"
        "> Could you review the draft by Friday?\n"
    )
    box.add(reply)

    # A reply I sent to my own message — must not become a pair.
    self_reply = EmailMessage()
    self_reply["From"] = "Me <me@example.com>"
    self_reply["To"] = "Me <me@example.com>"
    self_reply["Subject"] = "Re: note to self"
    self_reply["Message-ID"] = "<reply2@example.com>"
    self_reply["In-Reply-To"] = "<reply1@example.com>"
    self_reply["Date"] = "Mon, 05 Jan 2026 12:00:00 -0600"
    self_reply.set_content("Reminder to self about the thing.")
    box.add(self_reply)

    # Unrelated incoming with no reply — must not become a pair.
    other = EmailMessage()
    other["From"] = "Newsletter <news@lists.com>"
    other["To"] = "Me <me@example.com>"
    other["Subject"] = "Weekly digest"
    other["Message-ID"] = "<news1@lists.com>"
    other["Date"] = "Mon, 05 Jan 2026 09:00:00 -0600"
    other.set_content("This week's links...")
    box.add(other)

    box.flush()
    box.close()


def test_extract_pairs(tmp_data, tmp_path):
    mbox_path = tmp_path / "export.mbox"
    _make_mbox(mbox_path)

    pairs = mbox_ingest.extract_pairs(str(mbox_path))
    assert len(pairs) == 1

    p = pairs[0]
    assert p.incoming_from == "jane@x.com"
    assert p.incoming_from_name == "Jane Doe"
    assert p.incoming_subject == "Draft review"
    assert "review the draft" in p.incoming_body
    # reply cleaned: quoted block stripped, sign-off kept
    assert p.reply_body == (
        "Absolutely — I'll have comments back to you Thursday.\n\nBest,\nSimon"
    )
    assert p.my_address == "me@example.com"
    assert p.source == "mbox"
    assert p.reply_message_id == "<reply1@example.com>"
    assert p.reply_date.startswith("2026-01-05")


def test_empty_my_addresses_returns_nothing(tmp_data, tmp_path, monkeypatch):
    import config

    mbox_path = tmp_path / "export2.mbox"
    _make_mbox(mbox_path)
    monkeypatch.setattr(config, "MY_ADDRESSES", [])
    assert mbox_ingest.extract_pairs(str(mbox_path)) == []
