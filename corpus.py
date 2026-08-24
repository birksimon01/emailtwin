"""Corpus store: (incoming email -> my reply) pairs as JSONL on disk.

Each line is one pair. This file is both the retrieval corpus for drafting
and, later, the training set for a LoRA fine-tune — build it once, use it
for both.
"""

import hashlib
import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path

import config

logger = logging.getLogger(__name__)


@dataclass
class ReplyPair:
    """One (incoming email -> reply I actually sent) example."""

    incoming_from: str = ""        # bare address of the person who wrote to me
    incoming_from_name: str = ""   # their display name
    incoming_subject: str = ""
    incoming_body: str = ""        # cleaned plain text
    incoming_date: str = ""        # ISO-ish string, best effort
    reply_body: str = ""           # cleaned plain text of what I wrote
    reply_date: str = ""
    my_address: str = ""           # which of my addresses sent the reply
    source: str = ""               # "gmail-api" | "mbox"
    reply_message_id: str = ""     # RFC822 Message-ID of my reply (dedupe key)
    thread_id: str = ""            # provider thread id if known
    extra: dict = field(default_factory=dict)

    @property
    def dedupe_key(self) -> str:
        basis = self.reply_message_id or (
            self.incoming_from + self.reply_date + self.reply_body[:200]
        )
        return hashlib.sha256(basis.encode("utf-8", "replace")).hexdigest()[:16]

    def is_usable(self) -> bool:
        """Filter out pairs too degenerate to teach anything."""
        words = len(self.reply_body.split())
        return (
            bool(self.incoming_body.strip())
            and bool(self.reply_body.strip())
            and 2 <= words <= 1200
        )


def load_pairs(path: Path | None = None) -> list[ReplyPair]:
    path = path or config.PAIRS_PATH
    pairs: list[ReplyPair] = []
    if not path.exists():
        return pairs
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
                pairs.append(ReplyPair(**data))
            except (json.JSONDecodeError, TypeError) as e:
                logger.warning("Skipping malformed corpus line: %s", e)
    return pairs


def merge_pairs(new_pairs: list[ReplyPair], path: Path | None = None) -> tuple[int, int]:
    """Merge new pairs into the corpus, deduplicating. Returns (added, total)."""
    path = path or config.PAIRS_PATH
    existing = load_pairs(path)
    seen = {p.dedupe_key for p in existing}

    added = 0
    for p in new_pairs:
        if not p.is_usable():
            continue
        if p.dedupe_key in seen:
            continue
        seen.add(p.dedupe_key)
        existing.append(p)
        added += 1

    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for p in existing:
            f.write(json.dumps(asdict(p), ensure_ascii=False) + "\n")
    return added, len(existing)


def corpus_stats(pairs: list[ReplyPair]) -> dict:
    """Summary numbers for `cli.py stats` and the README sanity check."""
    if not pairs:
        return {"pairs": 0}
    recipients: dict[str, int] = {}
    total_words = 0
    for p in pairs:
        recipients[p.incoming_from] = recipients.get(p.incoming_from, 0) + 1
        total_words += len(p.reply_body.split())
    top = sorted(recipients.items(), key=lambda kv: -kv[1])[:10]
    return {
        "pairs": len(pairs),
        "unique_correspondents": len(recipients),
        "avg_reply_words": round(total_words / len(pairs), 1),
        "top_correspondents": top,
        "by_source": {
            s: sum(1 for p in pairs if p.source == s)
            for s in {p.source for p in pairs}
        },
    }
