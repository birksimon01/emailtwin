"""Claude API wrapper: rate limiting, streaming, refusal handling.

Carries over the token-aware sliding-window limiter from
business-automation/meeting_ai.py (tuned for a 10K input-tokens/min plan —
raise TOKEN_BUDGET_PER_MINUTE in .env on a higher tier). Transient errors
(429/5xx/connection) are retried by the SDK itself.

When REFUSAL_FALLBACK_ENABLED is on, requests include the server-side
fallback parameter: if the primary model declines on safety grounds, the API
re-runs the same request on REFUSAL_FALLBACK_MODEL within the same call.
"""

import logging
import time

import anthropic

import config

logger = logging.getLogger(__name__)

CHARS_PER_TOKEN = 4  # conservative English-text estimate

_token_usage_log: list[tuple[float, int]] = []  # (timestamp, tokens)

# Server-side refusal fallback is only supported on these primary models.
_FALLBACK_CAPABLE_PREFIXES = ("claude-opus-5", "claude-fable-5")


class DraftRefusedError(RuntimeError):
    """The model (and any fallback) declined to draft this email."""

    def __init__(self, explanation: str = ""):
        super().__init__(explanation or "Model declined this request")
        self.explanation = explanation


def _estimate_tokens(text_len: int) -> int:
    return text_len // CHARS_PER_TOKEN + 100


def _wait_for_token_budget(estimated_tokens: int) -> None:
    global _token_usage_log
    budget = config.TOKEN_BUDGET_PER_MINUTE
    while True:
        now = time.time()
        _token_usage_log = [
            (ts, tok) for ts, tok in _token_usage_log if now - ts < 60
        ]
        used = sum(tok for _, tok in _token_usage_log)
        if estimated_tokens <= budget - used or (
            used == 0 and estimated_tokens > budget
        ):
            _token_usage_log.append((now, estimated_tokens))
            return
        oldest_ts = _token_usage_log[0][0]
        wait = max(60 - (now - oldest_ts) + 1, 5)
        logger.info(
            "Rate limit: ~%d tokens used in last 60s, need %d. Waiting %.0fs...",
            used, estimated_tokens, wait,
        )
        time.sleep(wait)


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic(
        api_key=config.ANTHROPIC_API_KEY or None,
        max_retries=4,
    )


def _fallback_kwargs(model: str) -> dict:
    if config.REFUSAL_FALLBACK_ENABLED and model.startswith(
        _FALLBACK_CAPABLE_PREFIXES
    ):
        return {
            "betas": ["server-side-fallback-2026-06-01"],
            "extra_body": {
                "fallbacks": [{"model": config.REFUSAL_FALLBACK_MODEL}]
            },
        }
    return {}


def _finish(response) -> str:
    if response.stop_reason == "refusal":
        explanation = ""
        details = getattr(response, "stop_details", None)
        if details is not None:
            explanation = getattr(details, "explanation", "") or ""
        raise DraftRefusedError(explanation)
    text = "".join(
        block.text for block in response.content if block.type == "text"
    )
    return text.strip()


def complete(
    system: list[dict],
    user_content: str,
    max_tokens: int = 4096,
    model: str | None = None,
    stream: bool = False,
) -> str:
    """One system+user round trip, returning the response text.

    Args:
        system: list of system blocks; the last one should carry
            {"cache_control": {"type": "ephemeral"}} if it is stable
            across calls (the drafter's style guide is).
        user_content: the user turn.
        max_tokens: response cap.
        model: override config.DRAFT_MODEL.
        stream: use streaming (for long-input calls like style analysis,
            where a non-streaming request could hit HTTP timeouts).
    """
    model = model or config.DRAFT_MODEL
    client = _client()

    prompt_len = sum(len(b.get("text", "")) for b in system) + len(user_content)
    _wait_for_token_budget(_estimate_tokens(prompt_len))

    fallback_kwargs = _fallback_kwargs(model)
    kwargs = dict(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user_content}],
        **fallback_kwargs,
    )
    # The fallback parameter lives on the beta endpoint; plain requests use
    # the regular Messages API.
    api = client.beta.messages if fallback_kwargs else client.messages

    if stream:
        with api.stream(**kwargs) as s:
            response = s.get_final_message()
    else:
        response = api.create(**kwargs)

    served_by = getattr(response, "model", model)
    if served_by != model:
        logger.info("Request served by fallback model %s", served_by)
    return _finish(response)
