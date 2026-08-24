# emailtwin

Reads incoming email and files reply drafts that sound like me. It never
sends anything — drafts land in the Drafts folder for review.

Two output targets:

1. **Personal Gmail** — fully automated through the Gmail API + Claude API:
   a watcher polls the inbox and files draft replies directly into Gmail
   Drafts, threaded onto the right conversation.
2. **Work (UTH) mailbox** — no API pipeline (work mailbox, likely policy/PHI
   constraints). Instead, `voicepack` exports a self-contained voice
   document that **Claude in Chrome** uses to draft replies in Outlook Web,
   in the same voice.

## The approach (and the "can I train an LLM on my emails?" answer)

Yes — and this repo is built as the **hybrid** version of that idea:

- **Now: style prompting + retrieval.** Ingestion mines your real mail into
  (incoming email → the reply you actually wrote) pairs. At draft time the
  system retrieves your most relevant past replies — replies to *this
  person* first, then topically similar ones via BM25 — and injects them as
  few-shot examples next to a style guide distilled from your corpus plus
  hard measured stats (greeting/sign-off frequencies, length habits). With a
  frontier model this gets ~90% of "sounds like me" with no training run.
- **Later, if needed: fine-tuning.** The same cleaned corpus exports with
  `python cli.py export` as chat-format JSONL that drops straight into
  [Unsloth](https://github.com/unslothai/unsloth) or
  [Axolotl](https://github.com/axolotl-ai-cloud/axolotl) for a LoRA
  fine-tune of an open-weights model (Llama/Qwen/Mistral). Do this only if
  the prompted voice falls short; you'll want 500–5,000 clean pairs, and
  remember tuned weights *contain* your data — keep them private.

## Quickstart

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then edit: MY_ADDRESSES, ANTHROPIC_API_KEY
```

**Gmail OAuth** — the OAuth client JSON from `business-automation` works
here (same GCP project; enable the **Gmail API** on it). Copy it to
`credentials/oauth-client.json`, then:

```bash
python cli.py auth          # browser opens; grants gmail.readonly + gmail.compose
```

**Build the corpus and voice:**

```bash
python cli.py ingest --gmail                 # mine sent mail via the API
python cli.py ingest --mbox Sent.mbox        # and/or a Takeout/Thunderbird export
python cli.py stats                          # sanity-check pair count (aim 200+)
python cli.py build                          # distill style guide + stats (one API call)
```

**Draft:**

```bash
# paste-in test
python cli.py draft --text "Hey Simon, any chance you can review my abstract by Friday?" \
    --sender colleague@utexas.edu --subject "Abstract review"

# real thread, filed into Gmail Drafts
python cli.py draft --thread <THREAD_ID> --push

# steerable
python cli.py draft --thread <THREAD_ID> --instruction "decline politely, suggest next month" --push
```

**Automate:**

```bash
python cli.py watch --once   # one poll cycle, see what it does
python cli.py watch          # daemon: poll every POLL_INTERVAL_MINUTES
```

The watcher drafts only when the latest message in a recent inbox thread is
from someone else, skips bulk/no-reply mail, never re-drafts the same
message twice (`data/state.json`), and won't touch threads where a draft it
didn't create already exists. `DRAFT_MAX_PER_CYCLE` caps API spend.

To keep it running on a Mac, edit the paths in `com.emailtwin.watcher.plist`
and install it the same way as the business-automation notetaker:

```bash
cp com.emailtwin.watcher.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.emailtwin.watcher.plist
```

## The UTH mailbox (Claude in Chrome)

```bash
python cli.py voicepack      # writes data/voicepack.md
```

The voice pack bundles the style guide, the measured stats, and ~12 real
representative exchanges into one markdown file with usage instructions at
the top. Give it to Claude in Chrome (paste it into its instructions, or
keep it open in a tab and reference it), open Outlook Web, and ask it to
draft the reply to the open email "using my voice pack". Same voice, no API
access to the work mailbox.

If you can export UTH sent mail (Outlook → Thunderbird → mbox), ingest it
with `--mbox` — work-email examples make the voice pack dramatically better
for work-email tone. The corpus stays on your machine either way.

> **PHI caution:** the API pipeline is deliberately not pointed at the UTH
> mailbox. Check UTHealth policy before letting any tool — including a
> browser extension — process patient-related mail.

## How the pieces fit

```
ingest (gmail_ingest / mbox_ingest)
   └─ cleaning.py: HTML→text, strip quotes/signatures/footers
        └─ data/pairs.jsonl  ──────────────┬─ export → finetune.jsonl (LoRA later)
                                           ├─ build  → style_guide.md + style_stats.json
                                           └─ voicepack → voicepack.md (Claude in Chrome)
watch / draft
   └─ retrieval.py: same-recipient + BM25 examples
        └─ drafter.py: style guide (cached) + examples + thread → Claude
             └─ gmail_client.py: create draft in-thread (never sends)
```

Model calls go through `claude_client.py`: token-budget rate limiting
(carried over from business-automation), prompt caching on the stable style
prompt, and a server-side refusal fallback (if the primary model declines a
request on safety grounds, the API retries it on `REFUSAL_FALLBACK_MODEL`
inside the same call). Defaults: `claude-opus-5`, falling back to
`claude-opus-4-8` — both configurable in `.env`.

## Privacy

- `data/`, `credentials/`, `logs/`, and `.env` are gitignored — the corpus
  and tokens never leave your machine.
- Per draft, only the incoming thread plus the few retrieved examples go to
  the Anthropic API; API traffic is not used for training by default.
- The Gmail token holds `gmail.readonly` + `gmail.compose` — the code has
  no send scope at all; sending is always a human action in Gmail.

## Tests

```bash
python -m pytest tests/ -q
```

Fully offline — covers the cleaning heuristics, mbox pairing, retrieval
ranking, prompt assembly, and the watcher's skip logic.
