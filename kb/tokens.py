"""Token estimation for context budgeting.

The knowledge base is used by agents, so every retrieval surface has a small
token budget.  There is no tokenizer dependency, therefore the estimator is a
deliberately conservative heuristic:

* CJK characters are counted as ~0.85 token each (Chinese text is usually
  denser than that, so the estimate errs high);
* other characters are counted as ~1 token per 3.5 characters;
* a small constant accounts for wrappers.

Budgets are enforced against this estimate.  A real tokenizer can only produce
fewer tokens for the same text, so a "1200 token" pack should stay under the
real limit as well.
"""

from __future__ import annotations

from .tokenizer import is_cjk

_CHARS_PER_LATIN_TOKEN = 3.5


def estimate_tokens(text: str) -> int:
    """Rough, conservative token count for mixed Chinese/English text."""
    if not text:
        return 0
    cjk = 0
    latin = 0
    for char in text:
        if is_cjk(char):
            cjk += 1
        else:
            latin += 1
    return int(cjk * 0.85 + latin / _CHARS_PER_LATIN_TOKEN + 1)


def truncate_to_tokens(text: str, max_tokens: int, marker: str = "\n…（已截断）") -> str:
    """Truncate *text* so that its estimated token count fits *max_tokens*."""
    if max_tokens <= 0:
        return ""
    if estimate_tokens(text) <= max_tokens:
        return text
    budget = max(1, max_tokens - estimate_tokens(marker))
    used = 0
    cut = 0
    for index, char in enumerate(text):
        cost = 0.85 if is_cjk(char) else 1.0 / _CHARS_PER_LATIN_TOKEN
        if used + cost > budget:
            break
        used += cost
        cut = index + 1
    return text[:cut].rstrip() + marker


__all__ = ["estimate_tokens", "truncate_to_tokens"]
