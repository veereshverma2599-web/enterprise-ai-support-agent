"""One tokenizer, shared by BM25, the offline models and the metadata extractor."""

import re

STOPWORDS = frozenset(
    (
        "a about after all also am an and any are as at be because been before being but by can "
        "could did do does doing for from had has have having how i if in into is it its me my no "
        "not of on or our please should so some such than that the their them then there these "
        "they this those to too up us was we were what when where which while who whom why will "
        "with would you your tell know need want get"
    ).split()
)

_WORD = re.compile(r"[a-z0-9]+")
_JOINED = re.compile(r"\b(wi|e|on|off|sign|log|set)-(fi|mail|site|boarding|on|in|up|out)\b")


def stem(word: str) -> str:
    """Light suffix stripping, so that 'resets' and 'resetting' match 'reset'."""
    if len(word) <= 3 or word.isdigit():
        return word
    for suffix in ("ing", "ed", "ies", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            if suffix == "s" and word.endswith("ss"):
                return word
            base = word[: -len(suffix)]
            if suffix == "ies":
                return base + "y"
            if suffix in ("ing", "ed") and base[-1] == base[-2] and base[-1] not in "ls":
                base = base[:-1]
            return base.rstrip("e") if len(base) > 4 else base
    return word.rstrip("e") if len(word) > 4 else word


def tokenize(text: str) -> list[str]:
    lowered = _JOINED.sub(r"\1\2", text.lower())
    return [stem(w) for w in _WORD.findall(lowered) if w not in STOPWORDS]
