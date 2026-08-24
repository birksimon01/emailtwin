"""Gmail API client: OAuth, reading threads, creating reply drafts.

Same OAuth pattern as business-automation/gmail_client.py — the same GCP
OAuth client JSON works here (enable the Gmail API on that project). This
project requests two scopes:

    gmail.readonly  — read inbox/sent mail for ingestion and watching
    gmail.compose   — create drafts (the twin NEVER sends; you review and
                      hit send yourself in Gmail)

First-time setup:
    python cli.py auth
"""

import base64
import logging
from email.mime.text import MIMEText
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

import config
from cleaning import html_to_text

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
]


def build_service():
    """Build an authenticated Gmail API service using saved OAuth creds."""
    token_path = Path(config.GMAIL_TOKEN_PATH)
    creds = None

    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            token_path.write_text(creds.to_json())
        else:
            raise RuntimeError(
                "Gmail not authenticated (or scopes changed). "
                "Run `python cli.py auth` to set up Gmail access."
            )

    return build("gmail", "v1", credentials=creds)


def setup_oauth() -> bool:
    """Interactive OAuth flow; saves a refresh token for headless reuse."""
    creds_path = Path(config.GMAIL_OAUTH_CREDENTIALS_PATH)
    token_path = Path(config.GMAIL_TOKEN_PATH)

    if not creds_path.exists():
        print(
            f"ERROR: OAuth client credentials not found at {creds_path}\n"
            "\n"
            "Reuse the OAuth client from business-automation (it's the same\n"
            "kind of file), or create one:\n"
            "  1. console.cloud.google.com -> APIs & Services -> Library ->\n"
            "     enable 'Gmail API'\n"
            "  2. Credentials -> Create Credentials -> OAuth client ID ->\n"
            "     Desktop app -> download JSON\n"
            f"  3. Save it at {creds_path}\n"
        )
        return False

    token_path.parent.mkdir(parents=True, exist_ok=True)
    flow = InstalledAppFlow.from_client_secrets_file(str(creds_path), SCOPES)
    creds = flow.run_local_server(port=0)
    token_path.write_text(creds.to_json())
    print(f"Gmail OAuth token saved to {token_path}")
    return True


# --- Reading --------------------------------------------------------------


def headers_dict(message: dict) -> dict[str, str]:
    """{header-name: value} for a Gmail API message resource."""
    return {
        h["name"]: h.get("value", "")
        for h in message.get("payload", {}).get("headers", [])
    }


def _decode_part(data: str) -> str:
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded).decode("utf-8", errors="replace")


def extract_body(message: dict) -> str:
    """Best-effort plain-text body from a full-format message resource."""
    payload = message.get("payload", {})

    def walk(part) -> tuple[str, str]:
        """Return (plain, html) accumulated from this part tree."""
        mime = part.get("mimeType", "")
        data = part.get("body", {}).get("data")
        if data and mime == "text/plain":
            return _decode_part(data), ""
        if data and mime == "text/html":
            return "", _decode_part(data)
        plain, html = "", ""
        for sub in part.get("parts", []) or []:
            p, h = walk(sub)
            plain = plain or p
            html = html or h
        return plain, html

    plain, html = walk(payload)
    if plain.strip():
        return plain
    if html.strip():
        return html_to_text(html)
    return message.get("snippet", "")


def list_message_ids(service, query: str, limit: int) -> list[str]:
    """Message ids matching a Gmail search query, newest first."""
    ids: list[str] = []
    page_token = None
    while len(ids) < limit:
        resp = service.users().messages().list(
            userId="me",
            q=query,
            maxResults=min(500, limit - len(ids)),
            pageToken=page_token,
        ).execute()
        ids.extend(m["id"] for m in resp.get("messages", []))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    return ids[:limit]


def list_thread_ids(service, query: str, limit: int = 100) -> list[str]:
    """Thread ids matching a Gmail search query."""
    ids: list[str] = []
    page_token = None
    while len(ids) < limit:
        resp = service.users().threads().list(
            userId="me",
            q=query,
            maxResults=min(100, limit - len(ids)),
            pageToken=page_token,
        ).execute()
        ids.extend(t["id"] for t in resp.get("threads", []))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    return ids[:limit]


def get_thread(service, thread_id: str) -> dict:
    return service.users().threads().get(
        userId="me", id=thread_id, format="full"
    ).execute()


def get_message(service, message_id: str) -> dict:
    return service.users().messages().get(
        userId="me", id=message_id, format="full"
    ).execute()


def thread_ids_with_drafts(service) -> set[str]:
    """Threads that already have a draft (ours or hand-written) attached."""
    ids: set[str] = set()
    page_token = None
    while True:
        resp = service.users().drafts().list(
            userId="me", maxResults=100, pageToken=page_token
        ).execute()
        for d in resp.get("drafts", []):
            tid = d.get("message", {}).get("threadId")
            if tid:
                ids.add(tid)
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    return ids


# --- Writing (drafts only — never send) -----------------------------------


def create_reply_draft(
    service,
    thread_id: str,
    to: str,
    subject: str,
    body_text: str,
    in_reply_to: str = "",
    references: str = "",
) -> str:
    """Create a draft reply attached to a thread. Returns the draft id."""
    msg = MIMEText(body_text, "plain", "utf-8")
    msg["To"] = to
    if subject and not subject.lower().startswith("re:"):
        subject = "Re: " + subject
    msg["Subject"] = subject
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = (
            (references + " " + in_reply_to).strip() if references else in_reply_to
        )

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
    draft = service.users().drafts().create(
        userId="me",
        body={"message": {"raw": raw, "threadId": thread_id}},
    ).execute()
    draft_id = draft.get("id", "")
    logger.info("Created draft %s on thread %s (to %s)", draft_id, thread_id, to)
    return draft_id
