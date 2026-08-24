from corpus import ReplyPair, corpus_stats, load_pairs, merge_pairs


def _pair(i: int, **kw) -> ReplyPair:
    defaults = dict(
        incoming_from=f"person{i}@x.com",
        incoming_subject=f"Subject {i}",
        incoming_body=f"Question number {i}?",
        reply_body=f"Answer number {i}, happy to help.",
        reply_date=f"2026-01-{i + 1:02d}T00:00:00",
        reply_message_id=f"<msg{i}@x.com>",
        source="mbox",
    )
    defaults.update(kw)
    return ReplyPair(**defaults)


def test_merge_and_load_roundtrip(tmp_data):
    added, total = merge_pairs([_pair(1), _pair(2)])
    assert (added, total) == (2, 2)

    loaded = load_pairs()
    assert len(loaded) == 2
    assert loaded[0].incoming_from == "person1@x.com"
    assert loaded[0].reply_body.startswith("Answer number 1")


def test_merge_dedupes_by_message_id(tmp_data):
    merge_pairs([_pair(1)])
    added, total = merge_pairs([_pair(1), _pair(2)])
    assert (added, total) == (1, 2)


def test_unusable_pairs_filtered(tmp_data):
    empty_reply = _pair(3, reply_body="")
    one_word = _pair(4, reply_body="ok")
    no_incoming = _pair(5, incoming_body="   ")
    added, total = merge_pairs([empty_reply, one_word, no_incoming, _pair(6)])
    assert (added, total) == (1, 1)


def test_stats(tmp_data):
    merge_pairs([_pair(1), _pair(2, incoming_from="person1@x.com")])
    stats = corpus_stats(load_pairs())
    assert stats["pairs"] == 2
    assert stats["unique_correspondents"] == 1
    assert stats["by_source"] == {"mbox": 2}
