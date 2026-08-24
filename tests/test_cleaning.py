from cleaning import (
    clean_reply_body,
    html_to_text,
    is_bulk,
    normalize_whitespace,
    strip_quoted,
    strip_signature,
)


class TestStripQuoted:
    def test_gmail_on_wrote(self):
        text = (
            "Sounds good, see you then.\n\n"
            "On Mon, Jan 5, 2026 at 3:12 PM Jane Doe <jane@x.com> wrote:\n"
            "> Are we still on for Tuesday?\n"
        )
        assert strip_quoted(text) == "Sounds good, see you then."

    def test_gmail_on_wrote_wrapped_two_lines(self):
        text = (
            "Yes!\n\n"
            "On Mon, Jan 5, 2026 at 3:12 PM Jane Doe\n"
            "<jane@somewhere-long.example.com> wrote:\n"
            "> original\n"
        )
        assert strip_quoted(text) == "Yes!"

    def test_outlook_original_message(self):
        text = (
            "Thanks, will do.\n\n"
            "-----Original Message-----\n"
            "From: Bob <bob@x.com>\n"
            "Sent: Monday\n"
            "To: Me\n"
            "Subject: Hi\n\nold stuff"
        )
        assert strip_quoted(text) == "Thanks, will do."

    def test_outlook_underscore_rule(self):
        text = "Approved.\n\n________________________________\nFrom: Bob\nSent: Mon\nTo: me"
        assert strip_quoted(text) == "Approved."

    def test_bare_header_block(self):
        text = "Got it.\n\nFrom: Ann <ann@x.com>\nDate: Monday\nTo: Me <me@x.com>\nhistory"
        assert strip_quoted(text) == "Got it."

    def test_angle_bracket_lines_removed(self):
        text = "Reply line.\n> quoted one\n>> quoted two\nAnother mine."
        assert strip_quoted(text) == "Reply line.\nAnother mine."

    def test_forwarded_message(self):
        text = "FYI below.\n\n---------- Forwarded message ----------\nFrom: x"
        assert strip_quoted(text) == "FYI below."

    def test_no_quote_untouched(self):
        text = "Just a plain reply.\nSecond line."
        assert strip_quoted(text) == text


class TestStripSignature:
    def test_dash_dash_delimiter(self):
        text = "See attached.\n\n--\nSimon Birk\nMD/PhD Student\n713-555-0100"
        assert strip_signature(text) == "See attached."

    def test_sent_from_iphone(self):
        text = "On my way.\n\nSent from my iPhone"
        assert strip_signature(text) == "On my way."

    def test_get_outlook(self):
        text = "Will review tonight.\n\nGet Outlook for iOS"
        assert strip_signature(text) == "Will review tonight."

    def test_legal_footer_dropped(self):
        text = (
            "Numbers look right to me.\n\n"
            "This e-mail and any attachments are confidential and intended "
            "solely for the addressee. If you are not the intended recipient, "
            "please notify the sender."
        )
        assert strip_signature(text) == "Numbers look right to me."

    def test_keeps_personal_signoff(self):
        text = "Happy to help with that.\n\nBest,\nSimon"
        assert strip_signature(text) == text


class TestHtmlToText:
    def test_paragraphs_and_breaks(self):
        html = "<p>First line</p><p>Second<br>third</p>"
        out = html_to_text(html)
        assert "First line" in out
        assert "Second\nthird" in out

    def test_blockquote_dropped(self):
        html = "<div>My reply</div><blockquote>quoted history</blockquote>"
        out = html_to_text(html)
        assert "My reply" in out
        assert "quoted history" not in out

    def test_gmail_quote_class_dropped(self):
        html = '<div>Mine</div><div class="gmail_quote">old thread</div>'
        out = html_to_text(html)
        assert "Mine" in out
        assert "old thread" not in out

    def test_script_style_dropped(self):
        html = "<style>.a{}</style><div>Visible</div><script>x()</script>"
        assert html_to_text(html) == "Visible"


class TestBulk:
    def test_list_unsubscribe(self):
        assert is_bulk({"List-Unsubscribe": "<mailto:u@x.com>"}, "news@x.com")

    def test_precedence_bulk(self):
        assert is_bulk({"Precedence": "bulk"}, "a@b.com")

    def test_auto_submitted(self):
        assert is_bulk({"Auto-Submitted": "auto-generated"}, "a@b.com")

    def test_noreply_address(self):
        assert is_bulk({}, "no-reply@service.com")
        assert is_bulk({}, "donotreply@x.com")
        assert is_bulk({}, "notifications@github.com")

    def test_normal_sender_not_bulk(self):
        assert not is_bulk({"Subject": "hi"}, "jane@utexas.edu")


class TestPipeline:
    def test_normalize_collapses_blank_runs(self):
        assert normalize_whitespace("a\n\n\n\nb  ") == "a\n\nb"

    def test_full_reply_clean(self):
        text = (
            "Sure — Thursday works.\n\nBest,\nSimon\n\n"
            "Sent from my iPhone\n\n"
            "On Wed, Feb 4, 2026 at 9:00 AM Ann <ann@x.com> wrote:\n"
            "> Does Thursday work?\n"
        )
        assert clean_reply_body(text) == "Sure — Thursday works.\n\nBest,\nSimon"
