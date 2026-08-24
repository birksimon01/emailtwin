"""Email text cleaning: HTML to text, quoted-reply stripping, signature trimming.

The quality of the whole system rests on these heuristics — every training
pair and every few-shot example passes through here. The goal for a reply
body is "exactly the words I typed, nothing the mail client added".
"""

import re
from email.utils import parseaddr

try:
    from bs4 import BeautifulSoup

    _HAS_BS4 = True
except ImportError:  # pragma: no cover - exercised only without bs4 installed
    _HAS_BS4 = False


# Markers that introduce quoted/forwarded content. Everything from the first
# match onward is dropped.
_QUOTE_MARKERS = [
    # Gmail / Apple Mail: "On Mon, Jan 5, 2026 at 3:12 PM Jane Doe <j@x.com> wrote:"
    # The line can wrap, so allow newlines between "On" and "wrote:".
    re.compile(r"^On [^\n]{0,200}(\n[^\n]{0,200})?wrote:\s*$", re.MULTILINE),
    # Outlook classic
    re.compile(r"^-{3,}\s*Original Message\s*-{3,}\s*$", re.MULTILINE | re.IGNORECASE),
    # Outlook web / mobile: a long underscore rule before the From: block
    re.compile(r"^_{10,}\s*$", re.MULTILINE),
    # Bare header block starting a quoted message
    re.compile(r"^From:\s.+\n(Sent|Date):\s.+\nTo:\s.+$", re.MULTILINE),
    # Forwards
    re.compile(r"^\s*Begin forwarded message\s*:?\s*$", re.MULTILINE | re.IGNORECASE),
    re.compile(r"^-{5,}\s*Forwarded message\s*-{5,}\s*$", re.MULTILINE | re.IGNORECASE),
]

# Lines the mail client appends that are not the author's voice.
_TAGLINE_RES = [
    re.compile(r"^sent from my \S.*$", re.IGNORECASE),
    re.compile(r"^sent from mobile\.?$", re.IGNORECASE),
    re.compile(r"^get outlook for (ios|android)\b.*$", re.IGNORECASE),
    re.compile(r"^sent via \S+$", re.IGNORECASE),
]

# A trailing paragraph containing these phrases is a legal/institutional
# footer, not the author's writing.
_LEGAL_FOOTER_RE = re.compile(
    r"(confidential|intended recipient|intended solely|privileged"
    r"|unauthorized (use|disclosure)|please notify the sender)",
    re.IGNORECASE,
)


def html_to_text(html: str) -> str:
    """Convert an HTML email body to readable plain text."""
    if not html:
        return ""
    if _HAS_BS4:
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "head"]):
            tag.decompose()
        # Gmail wraps the quoted thread in <blockquote>/.gmail_quote — dropping
        # them here catches HTML-only quoting that the text heuristics miss.
        for tag in soup.find_all("blockquote"):
            tag.decompose()
        for tag in soup.find_all(class_=re.compile(r"gmail_quote")):
            tag.decompose()
        for br in soup.find_all("br"):
            br.replace_with("\n")
        for p in soup.find_all(["p", "div", "tr", "li"]):
            p.append("\n")
        text = soup.get_text()
    else:
        text = re.sub(r"<br\s*/?>", "\n", html, flags=re.IGNORECASE)
        text = re.sub(r"</(p|div|tr|li)>", "\n", text, flags=re.IGNORECASE)
        text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("\r\n", "\n").replace("\xa0", " ")
    return normalize_whitespace(text)


def normalize_whitespace(text: str) -> str:
    """Trim trailing spaces and collapse runs of blank lines to one."""
    lines = [ln.rstrip() for ln in text.split("\n")]
    out: list[str] = []
    blank = 0
    for ln in lines:
        if ln == "":
            blank += 1
            if blank > 1:
                continue
        else:
            blank = 0
        out.append(ln)
    return "\n".join(out).strip()


def strip_quoted(text: str) -> str:
    """Drop quoted replies, forwarded blocks, and '>' lines from a body."""
    if not text:
        return ""
    cut = len(text)
    for marker in _QUOTE_MARKERS:
        m = marker.search(text)
        if m and m.start() < cut:
            cut = m.start()
    text = text[:cut]
    lines = [ln for ln in text.split("\n") if not ln.lstrip().startswith(">")]
    return normalize_whitespace("\n".join(lines))


def strip_signature(text: str) -> str:
    """Trim client taglines, '--' signature blocks, and legal footers.

    Deliberately conservative: short human sign-offs ("Best, Simon") are part
    of the author's voice and are kept.
    """
    if not text:
        return ""
    # Standard signature delimiter: "-- " (or bare "--") alone on a line.
    m = re.search(r"^--\s*$", text, re.MULTILINE)
    if m:
        text = text[: m.start()]

    lines = text.split("\n")
    kept = [
        ln for ln in lines if not any(tag.match(ln.strip()) for tag in _TAGLINE_RES)
    ]
    text = "\n".join(kept)

    # Drop trailing legal-footer paragraphs.
    paragraphs = re.split(r"\n\s*\n", text)
    while paragraphs and _LEGAL_FOOTER_RE.search(paragraphs[-1]):
        paragraphs.pop()
    return normalize_whitespace("\n\n".join(paragraphs))


def clean_reply_body(text: str) -> str:
    """Full pipeline for a reply the user wrote."""
    return strip_signature(strip_quoted(text))


def clean_incoming_body(text: str, max_chars: int = 4000) -> str:
    """Full pipeline for an incoming message (kept as model context)."""
    cleaned = strip_signature(strip_quoted(text))
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rsplit("\n", 1)[0] + "\n[... truncated ...]"
    return cleaned


def address_of(header_value: str) -> str:
    """Extract the bare lowercase address from a From/To header value."""
    return parseaddr(header_value or "")[1].lower()


def display_name_of(header_value: str) -> str:
    """Extract the display name from a From/To header value."""
    return parseaddr(header_value or "")[0]


_NOREPLY_RE = re.compile(r"(no[-_.]?reply|do[-_.]?not[-_.]?reply|notifications?@)", re.IGNORECASE)


def is_bulk(headers: dict[str, str], sender: str) -> bool:
    """Heuristic: newsletters, notifications, and other mail nobody answers."""
    lower = {k.lower(): (v or "") for k, v in headers.items()}
    if "list-unsubscribe" in lower or "list-id" in lower:
        return True
    if lower.get("precedence", "").lower() in ("bulk", "list", "junk"):
        return True
    if lower.get("auto-submitted", "").lower() not in ("", "no"):
        return True
    if _NOREPLY_RE.search(sender or ""):
        return True
    return False
