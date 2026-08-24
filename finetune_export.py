"""Export the corpus as chat-format JSONL for LoRA fine-tuning.

This is the "hybrid" escape hatch: if prompted drafting ever falls short of
your voice, this file drops straight into Unsloth or Axolotl (both consume
the OpenAI-style messages format below) to fine-tune an open-weights model
on the exact same cleaned pairs the retrieval system uses.
"""

import json
import logging

import config
from corpus import ReplyPair

logger = logging.getLogger(__name__)

# Kept short and constant on purpose: the tuned model should learn the
# voice mapping itself, not depend on an elaborate prompt.
_FT_SYSTEM = "Write the email reply exactly as this person would write it."


def export_finetune(pairs: list[ReplyPair]) -> int:
    """Write data/finetune.jsonl; returns the number of records."""
    usable = [p for p in pairs if p.is_usable()]
    config.FINETUNE_PATH.parent.mkdir(parents=True, exist_ok=True)

    with open(config.FINETUNE_PATH, "w", encoding="utf-8") as f:
        for p in usable:
            record = {
                "messages": [
                    {"role": "system", "content": _FT_SYSTEM},
                    {
                        "role": "user",
                        "content": (
                            f"From: {p.incoming_from_name or p.incoming_from} "
                            f"<{p.incoming_from}>\n"
                            f"Subject: {p.incoming_subject}\n\n"
                            f"{p.incoming_body}"
                        ),
                    },
                    {"role": "assistant", "content": p.reply_body},
                ]
            }
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    logger.info(
        "Wrote %d training records to %s", len(usable), config.FINETUNE_PATH
    )
    return len(usable)
