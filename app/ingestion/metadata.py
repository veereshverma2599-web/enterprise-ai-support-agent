"""Derive title, category, access level and keywords for a document."""

import re
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import PurePath

from app.core.exceptions import InvalidInputError
from app.ingestion.loaders import LoadedDocument
from app.retrieval.text import tokenize

ACCESS_LEVELS = {"all", "staff"}

# Used only when the document does not declare a category itself.
CATEGORY_TERMS = {
    "network": "vpn wifi network gateway router dns",
    "security": "security phishing password mfa encryption malware incident",
    "hr": "leave holiday vacation payroll benefits parental employee",
    "finance": "expense reimbursement invoice receipt travel budget",
    "software": "software licence install application catalogue",
    "hardware": "laptop printer monitor battery device",
    "email": "outlook mailbox email calendar",
}


@dataclass(frozen=True)
class DocumentMetadata:
    title: str
    category: str
    access: str
    keywords: list[str]
    extra: dict[str, str]


def split_front_matter(text: str) -> tuple[dict[str, str], str]:
    """Read an optional leading block of 'key: value' lines between --- markers."""
    match = re.match(r"\A---\n(.*?)\n---\n", text, re.DOTALL)
    if not match:
        return {}, text
    fields = {}
    for line in match[1].splitlines():
        key, separator, value = line.partition(":")
        if separator and value.strip():
            fields[key.strip().lower()] = value.strip()
    return fields, text[match.end() :]


def infer_category(tokens: Counter) -> str:
    scores = {
        category: sum(tokens[t] for t in tokenize(terms))
        for category, terms in CATEGORY_TERMS.items()
    }
    best = max(scores, key=scores.get)
    return best if scores[best] >= 3 else "general"


def extract_metadata(
    document: LoadedDocument, access_override: str | None = None
) -> tuple[LoadedDocument, DocumentMetadata]:
    """Return the document without its front matter, plus its metadata."""
    fields = dict(document.properties)
    if document.extension != ".pdf":
        front, body = split_front_matter(document.pages[0].text)
        fields.update(front)
        document = replace(document, pages=[replace(document.pages[0], text=body)])

    full_text = "\n".join(p.text for p in document.pages)
    heading = re.search(r"^#\s+(.+)$", full_text, re.MULTILINE)
    title = fields.pop("title", None) or (heading and heading[1].strip())
    if not title:
        title = PurePath(document.filename).stem.replace("_", " ").replace("-", " ").title()

    # An explicit choice by the uploader wins over what the file says about itself.
    access = (access_override or fields.pop("access", "all")).lower()
    fields.pop("access", None)
    if access not in ACCESS_LEVELS:
        raise InvalidInputError(f"access must be one of: {', '.join(sorted(ACCESS_LEVELS))}")

    tokens = Counter(t for t in tokenize(full_text) if len(t) > 3 and not t.isdigit())
    category = (fields.pop("category", None) or infer_category(tokens)).lower()
    return document, DocumentMetadata(
        title=title[:300],
        category=category[:50],
        access=access,
        keywords=[word for word, _ in tokens.most_common(8)],
        extra=fields,
    )
