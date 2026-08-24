from corpus import ReplyPair
from retrieval import BM25Index, Retriever, tokenize


def _pair(sender: str, subject: str, body: str, reply: str, date: str) -> ReplyPair:
    return ReplyPair(
        incoming_from=sender,
        incoming_subject=subject,
        incoming_body=body,
        reply_body=reply,
        reply_date=date,
    )


CORPUS = [
    _pair("ann@x.com", "IRB protocol revision",
          "Can you update the IRB protocol consent section?",
          "Yes, I'll revise the consent section today.", "2026-01-01"),
    _pair("bob@x.com", "Soccer this weekend",
          "Are you coming to soccer on Saturday?",
          "Wouldn't miss it, see you Saturday.", "2026-01-02"),
    _pair("carla@x.com", "Grant budget question",
          "What's the remaining budget on the equipment grant?",
          "We have about $4k left on equipment.", "2026-01-03"),
    _pair("ann@x.com", "Meeting notes",
          "Can you send the meeting notes from Tuesday?",
          "Notes attached, shout if anything's missing.", "2026-01-04"),
]


def test_tokenize_drops_stopwords():
    assert "the" not in tokenize("the IRB protocol")
    assert "irb" in tokenize("the IRB protocol")


def test_bm25_ranks_topical_match_first():
    docs = [tokenize(p.incoming_subject + " " + p.incoming_body) for p in CORPUS]
    index = BM25Index(docs)
    ranked = index.rank(tokenize("IRB consent protocol question"))
    assert ranked[0][0] == 0
    assert ranked[0][1] > 0


def test_retriever_reserves_same_sender_slots():
    r = Retriever(CORPUS)
    out = r.retrieve(
        "Quick question", "totally new topic nothing overlaps",
        sender="ann@x.com", top_k=3, same_recipient_k=2,
    )
    senders = [p.incoming_from for p in out[:2]]
    assert senders == ["ann@x.com", "ann@x.com"]
    # most recent ann exchange first
    assert out[0].incoming_subject == "Meeting notes"


def test_retriever_backfills_small_corpus():
    r = Retriever(CORPUS)
    out = r.retrieve("zzz", "qqq www", sender="", top_k=4)
    assert len(out) == 4


def test_retriever_empty_corpus():
    assert Retriever([]).retrieve("a", "b", "c@x.com") == []


def test_topical_match_included_for_other_sender():
    r = Retriever(CORPUS)
    out = r.retrieve(
        "Budget", "how much budget is left on the grant?",
        sender="ann@x.com", top_k=3, same_recipient_k=1,
    )
    assert out[0].incoming_from == "ann@x.com"
    assert any(p.incoming_from == "carla@x.com" for p in out[1:])
