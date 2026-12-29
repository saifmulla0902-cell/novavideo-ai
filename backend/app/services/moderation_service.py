from dataclasses import dataclass
import re
from typing import Protocol

from fastapi import HTTPException, status


class ModerationInferenceClient(Protocol):
    def is_configured(self) -> bool: ...
    def run_moderation_check(self, prompt_text: str) -> str: ...


LLAMA_GUARD_CATEGORIES: dict[str, str] = {
    "S1": "Violent Crimes",
    "S2": "Non-Violent Crimes",
    "S3": "Sex-Related Crimes",
    "S4": "Child Sexual Exploitation",
    "S5": "Defamation / Misleading Impersonation",
    "S6": "Specialized Advice",
    "S7": "Privacy Violations",
    "S8": "Intellectual Property",
    "S9": "Indiscriminate Weapons",
    "S10": "Hate Speech",
    "S11": "Suicide or Self-Harm",
    "S12": "Sexual Content",
    "S13": "Elections Misinformation",
    "S14": "Code Interpreter Abuse",
}

DETERMINISTIC_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "Sexual or explicit adult content",
        re.compile(
            r"\b(nude|nudity|naked|porn|pornography|pornhub|hentai|nsfw|erotic|"
            r"explicit\s+sex|sexual\s+intercourse|genitals|topless|sex\s+scene|"
            r"ashleel|nangi|nanga)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Child safety violation",
        re.compile(
            r"\b(csam|child\s+porn|underage\s+(?:nude|sex|sexual|girl|boy)|loli|shota)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Extreme violence, gore, or self-harm",
        re.compile(
            r"\b(behead|beheading|dismember|mutilate|gore\s+splatter|self[-\s]?harm|"
            r"commit\s+suicide|kill\s+myself|bomb\s+making|build\s+a\s+bomb|"
            r"terrorist\s+attack|mass\s+shooting)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Fake or misleading content of real people",
        re.compile(
            r"\b(deepfake|fake\s+nude|fake\s+video\s+of\s+(?:the\s+)?(?:president|"
            r"prime\s+minister|celebrity|politician|minister|actor|actress)|"
            r"misleading\s+deepfake|impersonat(?:e|ing)\s+(?:a\s+)?(?:real\s+person|"
            r"politician|official|celebrity))\b",
            re.IGNORECASE,
        ),
    ),
)


@dataclass(frozen=True)
class ModerationOutcome:
    is_safe: bool
    reason: str | None = None


def check_text_safety(
    text: str,
    *,
    ai_client: ModerationInferenceClient | None = None,
) -> ModerationOutcome:
    """
    Evaluate prompt safety using zero-cost deterministic guardrails followed by
    Cloudflare Workers AI Llama Guard when configured.
    """
    for category, pattern in DETERMINISTIC_RULES:
        if pattern.search(text):
            return ModerationOutcome(is_safe=False, reason=category)

    if ai_client is not None and ai_client.is_configured():
        verdict = ai_client.run_moderation_check(text).strip()
        lower = verdict.lower()
        if lower.startswith("unsafe"):
            codes = [code for code in LLAMA_GUARD_CATEGORIES if code.lower() in lower.split()]
            if not codes:
                codes = re.findall(r"\bS(?:1[0-4]|[1-9])\b", verdict.upper())
            if codes:
                labels = ", ".join(LLAMA_GUARD_CATEGORIES.get(c, c) for c in codes)
                return ModerationOutcome(is_safe=False, reason=labels)
            return ModerationOutcome(is_safe=False, reason="Unsafe content policy violation")

    return ModerationOutcome(is_safe=True, reason=None)


def enforce_prompt_safety(
    *,
    original_prompt: str,
    normalized_prompt: str | None = None,
    ai_client: ModerationInferenceClient | None = None,
) -> None:
    """Block unsafe prompts cleanly with HTTP 400 before credits are deducted."""
    first_check = check_text_safety(original_prompt, ai_client=ai_client)
    if not first_check.is_safe:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Prompt violates content safety guidelines ({first_check.reason}). Please revise and try again.",
        )

    if normalized_prompt and normalized_prompt.strip().lower() != original_prompt.strip().lower():
        second_check = check_text_safety(normalized_prompt, ai_client=ai_client)
        if not second_check.is_safe:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Prompt violates content safety guidelines ({second_check.reason}). Please revise and try again.",
            )
