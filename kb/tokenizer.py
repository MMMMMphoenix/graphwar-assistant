"""Tokenizer for a mixed Chinese / English / source-code corpus.

The corpus is mostly Chinese prose with English identifiers and numbers.  A
plain whitespace tokenizer would index whole Chinese sentences as one token, so
Chinese runs are indexed as overlapping character bigrams (a standard trick for
Chinese retrieval without a dictionary) while ASCII identifiers are split into
searchable sub-words (``solve_shots`` -> ``solve_shots``, ``solve``, ``shots``).

There is no stemming and no external dictionary; the behaviour is deterministic
and identical for indexing and querying.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

# Basic CJK, extension A, compatibility ideographs and the BMP portion of the
# supplementary planes.  Punctuation is intentionally excluded.
_CJK_RANGES: tuple[tuple[int, int], ...] = (
    (0x3400, 0x4DBF),
    (0x4E00, 0x9FFF),
    (0xF900, 0xFAFF),
    (0x20000, 0x2FA1F),
)

_ASCII_WORD_RE = re.compile(r"[A-Za-z0-9_]+")
_SUBWORD_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")

# Deliberately small English stop list.  Chinese is not filtered: bigram IDF
# already down-weights grammatical noise, and removing characters would break
# common word boundaries.
_STOPWORDS: frozenset[str] = frozenset(
    """
    a an and are as at be been being but by can could did do does for from had
    has have he her here him his how i if in into is it its may might more most
    no not of on one only or other our out over she should so some such than
    that the their them then there these they this those to too two up us use
    used using very was we were what when where which while who will with would
    you your
    """.split()
)


def is_cjk(ch: str) -> bool:
    code = ord(ch)
    return any(low <= code <= high for low, high in _CJK_RANGES)


_QUERY_FILLERS = (
    "为什么",
    "是什么",
    "什么是",
    "什么时候",
    "怎么",
    "如何",
    "哪些",
    "哪个",
    "什么",
    "多少",
    "是否",
    "能否",
    "可以",
    "需要",
    "应该",
    "帮我",
    "请问",
    "一下",
    "吗",
    "呢",
    "的",
)


def strip_query_filler(text: str) -> str:
    """Remove interrogative filler so bigrams match the answer text instead.

    Only the query is cleaned; the indexed text is untouched.  This keeps
    "为什么命令必须用 py -3" focused on "命令 py -3" instead of indexing the
    bigrams of "为什么".
    """
    cleaned = normalize_text(text)
    for filler in _QUERY_FILLERS:
        if filler in cleaned:
            cleaned = cleaned.replace(filler, " ")
    return cleaned


@lru_cache(maxsize=4096)
def _identifier_tokens(raw: str) -> tuple[str, ...]:
    """Split an ASCII identifier into a lowercase token plus sub-words."""
    tokens: list[str] = []
    seen: set[str] = set()

    def add(token: str) -> None:
        if not token or token in seen:
            return
        if token in _STOPWORDS:
            return
        seen.add(token)
        tokens.append(token)

    lowered = raw.lower()
    add(lowered)
    for segment in raw.split("_"):
        if not segment:
            continue
        for sub in _SUBWORD_RE.findall(segment):
            add(sub.lower())
    return tuple(tokens)


def normalize_text(text: str) -> str:
    """NFKC-normalize so full-width ASCII and CJK punctuation behave sanely."""
    return unicodedata.normalize("NFKC", text)


def tokenize(text: str) -> list[str]:
    """Return the ordered token stream for *text* (index and query use this)."""
    if not text:
        return []
    text = normalize_text(text)
    tokens: list[str] = []
    i = 0
    length = len(text)
    while i < length:
        ch = text[i]
        if is_cjk(ch):
            j = i + 1
            while j < length and is_cjk(text[j]):
                j += 1
            run = text[i:j]
            if len(run) == 1:
                tokens.append(run)
            else:
                tokens.extend(run[k : k + 2] for k in range(len(run) - 1))
            i = j
        elif ch.isascii() and (ch.isalnum() or ch == "_"):
            j = i + 1
            while j < length and text[j].isascii() and (text[j].isalnum() or text[j] == "_"):
                j += 1
            tokens.extend(_identifier_tokens(text[i:j]))
            i = j
        else:
            i += 1
    return tokens


def query_terms(query: str) -> tuple[list[str], list[str]]:
    """Tokenize a query.

    Returns ``(terms, cjk_chars)`` where *terms* is de-duplicated in order and
    *cjk_chars* contains the CJK characters needed for the single-character
    fallback (bigrams cannot represent a one-character query).
    """
    terms: list[str] = []
    seen: set[str] = set()
    for token in tokenize(query):
        if token not in seen:
            seen.add(token)
            terms.append(token)
    cjk_chars = [ch for ch in normalize_text(query) if is_cjk(ch)]
    return terms, cjk_chars


def term_frequencies(tokens: list[str]) -> dict[str, float]:
    counts: dict[str, float] = {}
    for token in tokens:
        counts[token] = counts.get(token, 0.0) + 1.0
    return counts


def token_count(tokens: list[str]) -> float:
    return float(len(tokens))
