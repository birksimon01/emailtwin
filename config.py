"""Configuration loader. Reads .env file and exposes constants.

Same pattern as business-automation/config.py so the two projects feel alike.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=True)

BASE_DIR = Path(__file__).parent
DATA_DIR = Path(os.getenv("EMAILTWIN_DATA_DIR", str(BASE_DIR / "data")))

# --- Identity -------------------------------------------------------------
# Comma-separated list of addresses that count as "me" when pairing
# (incoming email -> my reply) and when deciding whether a thread awaits
# my reply. Include every address you send from in the exports you ingest.
MY_ADDRESSES = [
    a.strip().lower()
    for a in os.getenv("MY_ADDRESSES", "").split(",")
    if a.strip()
]
MY_NAME = os.getenv("MY_NAME", "")

# --- Anthropic (Claude API) ----------------------------------------------
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
DRAFT_MODEL = os.getenv("EMAILTWIN_MODEL", "claude-opus-5")
# Server-side refusal fallback: if the primary model declines a request on
# safety grounds, the API re-runs it on the fallback model in the same call.
REFUSAL_FALLBACK_MODEL = os.getenv("REFUSAL_FALLBACK_MODEL", "claude-opus-4-8")
REFUSAL_FALLBACK_ENABLED = (
    os.getenv("REFUSAL_FALLBACK_ENABLED", "true").lower() == "true"
)
# Sliding-window input-token budget (per minute). Matches the rate limit the
# business-automation pipeline was tuned for; raise it if your API tier allows.
TOKEN_BUDGET_PER_MINUTE = int(os.getenv("TOKEN_BUDGET_PER_MINUTE", "10000"))

# --- Corpus / retrieval ---------------------------------------------------
PAIRS_PATH = DATA_DIR / "pairs.jsonl"
STYLE_GUIDE_PATH = DATA_DIR / "style_guide.md"
STYLE_STATS_PATH = DATA_DIR / "style_stats.json"
VOICEPACK_PATH = DATA_DIR / "voicepack.md"
STATE_PATH = DATA_DIR / "state.json"
FINETUNE_PATH = DATA_DIR / "finetune.jsonl"

# How many past replies to inject as few-shot examples per draft.
RETRIEVAL_TOP_K = int(os.getenv("RETRIEVAL_TOP_K", "6"))
# Of those, how many slots are reserved for replies to the same person.
RETRIEVAL_SAME_RECIPIENT_K = int(os.getenv("RETRIEVAL_SAME_RECIPIENT_K", "3"))

# --- Gmail ----------------------------------------------------------------
GMAIL_OAUTH_CREDENTIALS_PATH = os.getenv(
    "GMAIL_OAUTH_CREDENTIALS_PATH",
    str(BASE_DIR / "credentials" / "oauth-client.json"),
)
GMAIL_TOKEN_PATH = os.getenv(
    "GMAIL_TOKEN_PATH",
    str(BASE_DIR / "credentials" / "gmail-token.json"),
)

# --- Watcher (daemon) -----------------------------------------------------
POLL_INTERVAL_MINUTES = int(os.getenv("POLL_INTERVAL_MINUTES", "10"))
# Only consider inbox threads whose latest message is at most this old.
WATCH_WINDOW_DAYS = int(os.getenv("WATCH_WINDOW_DAYS", "3"))
# Safety valve: at most this many new drafts per poll cycle.
DRAFT_MAX_PER_CYCLE = int(os.getenv("DRAFT_MAX_PER_CYCLE", "5"))
# Extra Gmail search terms ANDed into the watcher query, e.g. "-label:lists".
WATCH_EXTRA_QUERY = os.getenv("WATCH_EXTRA_QUERY", "")

# --- Logging --------------------------------------------------------------
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOG_FILE = os.getenv("LOG_FILE", str(BASE_DIR / "logs" / "emailtwin.log"))
