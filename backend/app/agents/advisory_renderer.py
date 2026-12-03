from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

_SRC_ID_RE = re.compile(r"SRC-\d{3}", re.IGNORECASE)

_VERDICT_HEADERS: dict[tuple[str, str], tuple[str, str]] = {
    ("PERMITTED", "action"): ("Yes", "PERMITTED"),
    ("NOT_PERMITTED", "action"): ("No", "NOT PERMITTED"),
    ("CONDITIONAL", "action"): ("Conditional (Yes, subject to conditions)", "PERMITTED SUBJECT TO CONDITIONS"),
    ("PERMITTED", "levy"): ("Yes", "APPLICABLE"),
    ("NOT_PERMITTED", "levy"): ("No", "NOT APPLICABLE"),
    ("CONDITIONAL", "levy"): ("Conditional (Yes, subject to conditions)", "APPLICABLE SUBJECT TO CONDITIONS"),
}


class AdvisoryBullet(BaseModel):
    """Single grounded advisory bullet with SRC-XXX references."""

    text: str = Field(..., min_length=1)
    src: list[str] = Field(default_factory=list)

    @field_validator("text", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> str:
        if not isinstance(value, str):
            raise ValueError("Bullet text must be a string")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Bullet text must not be empty")
        return cleaned

    @field_validator("src", mode="before")
    @classmethod
    def _normalize_src(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            items = [value]
        elif isinstance(value, list):
            items = [str(item) for item in value if item]
        else:
            raise ValueError("Bullet src must be a list of source IDs")

        normalized: list[str] = []
        for item in items:
            matches = _SRC_ID_RE.findall(item)
            if matches:
                for m in matches:
                    sid = m.upper()
                    if sid not in normalized:
                        normalized.append(sid)
            else:
                tok = item.strip().upper()
                if tok and tok not in normalized:
                    normalized.append(tok)
        return normalized


class StructuredAdvisory(BaseModel):
    """Structured JSON output contract for LLM Call #2."""

    verdict: Literal["PERMITTED", "NOT_PERMITTED", "CONDITIONAL", "FURTHER_VERIFICATION"]
    verdict_family: Literal["action", "levy"] = "action"
    why_yes: list[AdvisoryBullet] = Field(default_factory=list)
    why_no: list[AdvisoryBullet] = Field(default_factory=list)
    compliance: list[AdvisoryBullet] = Field(default_factory=list)

    @field_validator("verdict", mode="before")
    @classmethod
    def _normalize_verdict(cls, value: Any) -> str:
        if not isinstance(value, str):
            raise ValueError("verdict must be a string")
        return value.strip().upper().replace(" ", "_").replace("-", "_")

    @field_validator("verdict_family", mode="before")
    @classmethod
    def _normalize_family(cls, value: Any) -> str:
        if value is None:
            return "action"
        if not isinstance(value, str):
            raise ValueError("verdict_family must be a string")
        cleaned = value.strip().lower()
        return cleaned or "action"


def _format_bullet(bullet: AdvisoryBullet) -> str:
    text = bullet.text.strip()
    missing_srcs = [sid for sid in bullet.src if sid not in text.upper()]
    if not missing_srcs:
        return f"- {text}"

    cite_block = f"[{', '.join(missing_srcs)}]"
    if text.endswith("."):
        return f"- {text[:-1].rstrip()} {cite_block}."
    return f"- {text} {cite_block}"


def render_advisory(data: dict[str, Any] | StructuredAdvisory) -> str:
    """Renders a validated structured advisory into gst-advisory-format.md markdown."""
    model = data if isinstance(data, StructuredAdvisory) else StructuredAdvisory.model_validate(data)

    if model.verdict == "FURTHER_VERIFICATION":
        label, tag = ("Further Verification Required", "FURTHER VERIFICATION REQUIRED")
    else:
        label, tag = _VERDICT_HEADERS[(model.verdict, model.verdict_family)]

    sections: list[str] = [f"**{label}** [{tag}]"]

    if model.verdict == "PERMITTED":
        if model.why_yes:
            lines = ["**Why Yes**", *(_format_bullet(b) for b in model.why_yes)]
            sections.append("\n".join(lines))
    elif model.verdict == "NOT_PERMITTED":
        if model.why_no:
            lines = ["**Why No**", *(_format_bullet(b) for b in model.why_no)]
            sections.append("\n".join(lines))
    else:
        if model.why_yes:
            lines = ["**Why Yes**", *(_format_bullet(b) for b in model.why_yes)]
            sections.append("\n".join(lines))
        if model.why_no:
            lines = [
                "**Why No (Exceptions / When Not Applicable)**",
                *(_format_bullet(b) for b in model.why_no),
            ]
            sections.append("\n".join(lines))

    if model.compliance:
        lines = ["**Compliance & Procedural Notes**", *(_format_bullet(b) for b in model.compliance)]
        sections.append("\n".join(lines))

    return "\n\n".join(sections)
