"""Retrieve the past replies most relevant to a new incoming email.

Two signals, blended:
  1. Same-recipient history — how I actually write to *this person* is the
     strongest style evidence there is. A few slots are reserved for it.
  2. BM25 lexical similarity over (subject + body) — finds topically similar
     exchanges regardless of who they were with.

BM25 is implemented by hand (~40 lines) to keep the dependency list short;
swap in real embeddings later if lexical retrieval ever feels too shallow.
"""

import math
import re
from collections import Counter

import config
from corpus import ReplyPair

_TOKEN_RE = re.compile(r"[a-z0-9']+")

_STOPWORDS = frozenset(
    """a an and are as at be but by for from has have i if in is it its me my
    of on or our so that the their them they this to was we were will with you
    your""".split()
)


def tokenize(text: str) -> list[str]:
    return [
        t for t in _TOKEN_RE.findall(text.lower())
        if t not in _STOPWORDS and len(t) > 1
    ]


class BM25Index:
    """Okapi BM25 over a list of documents (token lists)."""

    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.docs = docs
        self.doc_lens = [len(d) for d in docs]
        self.avg_len = (sum(self.doc_lens) / len(docs)) if docs else 0.0
        self.doc_freqs: list[Counter] = [Counter(d) for d in docs]
        df: Counter = Counter()
        for d in docs:
            df.update(set(d))
        n = len(docs)
        self.idf = {
            term: math.log(1 + (n - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

    def score(self, query_tokens: list[str], doc_idx: int) -> float:
        freqs = self.doc_freqs[doc_idx]
        dl = self.doc_lens[doc_idx] or 1
        score = 0.0
        for term in query_tokens:
            if term not in freqs:
                continue
            idf = self.idf.get(term, 0.0)
            tf = freqs[term]
            denom = tf + self.k1 * (1 - self.b + self.b * dl / (self.avg_len or 1))
            score += idf * tf * (self.k1 + 1) / denom
        return score

    def rank(self, query_tokens: list[str]) -> list[tuple[int, float]]:
        scored = [
            (i, self.score(query_tokens, i)) for i in range(len(self.docs))
        ]
        scored.sort(key=lambda t: -t[1])
        return scored


class Retriever:
    def __init__(self, pairs: list[ReplyPair]):
        self.pairs = pairs
        self.index = BM25Index(
            [tokenize(p.incoming_subject + " " + p.incoming_body) for p in pairs]
        )

    def retrieve(
        self,
        incoming_subject: str,
        incoming_body: str,
        sender: str = "",
        top_k: int | None = None,
        same_recipient_k: int | None = None,
    ) -> list[ReplyPair]:
        """Return up to top_k example pairs for this incoming email."""
        if not self.pairs:
            return []
        top_k = top_k if top_k is not None else config.RETRIEVAL_TOP_K
        same_k = (
            same_recipient_k
            if same_recipient_k is not None
            else config.RETRIEVAL_SAME_RECIPIENT_K
        )

        query = tokenize(incoming_subject + " " + incoming_body)
        ranked = self.index.rank(query)

        chosen: list[int] = []
        sender = (sender or "").lower()

        if sender:
            # Reserved slots: this person's history, most recent first.
            same = [
                i for i, p in enumerate(self.pairs)
                if p.incoming_from == sender
            ]
            same.sort(key=lambda i: self.pairs[i].reply_date, reverse=True)
            chosen.extend(same[:same_k])

        for i, score in ranked:
            if len(chosen) >= top_k:
                break
            if i in chosen or score <= 0.0:
                continue
            chosen.append(i)

        # Backfill with the most recent replies if retrieval came up short
        # (tiny corpus, or an incoming email with no overlapping vocabulary).
        if len(chosen) < min(top_k, len(self.pairs)):
            recent = sorted(
                range(len(self.pairs)),
                key=lambda i: self.pairs[i].reply_date,
                reverse=True,
            )
            for i in recent:
                if len(chosen) >= top_k:
                    break
                if i not in chosen:
                    chosen.append(i)

        return [self.pairs[i] for i in chosen]
