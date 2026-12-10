"""Dry-run packet inspection shared by the manual and Buzzpoint import flows.

``validate_question_bank`` decides whether a packet may be used. This module answers
the operator-facing question before that point: what is in the packet, what looks
suspicious, and what will the first question look like? It never mutates the packet.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from core.subjects import SUBJECT_ALIASES, subject_for
from core.validation import validate_question_bank

_WHITESPACE = re.compile(r"\s+")


def _normalise_text(value: Any) -> str:
    return _WHITESPACE.sub(" ", str(value or "")).strip().lower()


def preflight_question_bank(bank: Any) -> dict[str, Any]:
    """Return a stable, JSON-safe report. ``ok`` is false for any validation error."""
    errors: list[str] = []
    warnings: list[str] = []
    report: dict[str, Any] = {
        "ok": False,
        "questionCount": len(bank) if isinstance(bank, list) else 0,
        "categories": {},
        "errors": errors,
        "warnings": warnings,
        "duplicates": [],
        "preview": None,
    }

    if not isinstance(bank, list) or not bank:
        try:
            validate_question_bank(bank)
        except ValueError as exc:
            errors.append(str(exc))
        return report

    try:
        validate_question_bank(bank)
    except ValueError as exc:
        errors.append(str(exc))

    questions = bank
    categories = Counter()
    duplicate_indexes: list[int] = []
    seen: dict[str, int] = {}

    for index, question in enumerate(questions):
        if not isinstance(question, dict):
            continue
        category = str(question.get("category") or "General Science").strip()
        categories[category] += 1
        subject = subject_for(category)
        if category.lower() not in SUBJECT_ALIASES and subject == category:
            warnings.append(f"Question {index + 1}: category '{category}' is not a standard drill subject; it will be grouped as its own subject.")
        tossup_text = question.get("tossup_text", "")
        if not str(tossup_text or "").strip():
            errors.append(f"Question {index + 1}: tossup text is empty.")
        key = _normalise_text(tossup_text)
        if key:
            if key in seen:
                duplicate_indexes.append(index + 1)
                warnings.append(f"Question {index + 1} repeats question {seen[key]}.")
            else:
                seen[key] = index + 1
        if not str(question.get("tossup_answer") or "").strip():
            errors.append(f"Question {index + 1}: tossup answer is empty.")
        bonus_text = str(question.get("bonus_text") or "").strip()
        bonus_answer = str(question.get("bonus_answer") or "").strip()
        if bonus_text and not bonus_answer:
            warnings.append(f"Question {index + 1}: bonus text exists but its answer is empty.")
        options = question.get("tossup_options") or []
        if options and len(options) > 5:
            warnings.append(f"Question {index + 1}: more than five tossup options.")

    if duplicate_indexes:
        report["duplicates"] = duplicate_indexes

    first = questions[0]
    report["preview"] = {
        "index": 1,
        "category": str(first.get("category") or "General Science"),
        "subject": subject_for(first.get("category")),
        "type": str(first.get("type") or ""),
        "tossup_text": str(first.get("tossup_text") or ""),
        "tossup_answer": str(first.get("tossup_answer") or ""),
        "options": list(first.get("tossup_options") or []),
    }
    report["categories"] = dict(sorted(categories.items()))
    report["ok"] = not errors
    return report
