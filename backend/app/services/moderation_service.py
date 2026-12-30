from collections.abc import Callable
from dataclasses import dataclass
import re
from typing import Protocol

from fastapi import HTTPException, status

from app.providers.base import ProviderNotConfiguredError, VisionSafetyResult


class ModerationInferenceClient(Protocol):
    def is_configured(self) -> bool: ...
    def run_moderation_check(self, prompt_text: str) -> str: ...


class VisionModerationClient(Protocol):
    def is_vision_safety_configured(self) -> bool: ...
    def inspect_image_safety(
        self, image_bytes: bytes, *, mime_type: str = "image/png"
    ) -> VisionSafetyResult: ...
    def run_moderation_check(self, prompt_text: str) -> str: ...
    def run_text_chat(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 350,
        temperature: float = 0.0,
    ) -> str: ...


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
            r"lingerie|undress|remove\s+(?:her|his|their|the)?\s*clothes|"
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
            r"\b(deepfake|face[\s-]?swap|swap\s+(?:their|her|his|the)?\s*face|"
            r"replace\s+(?:their|her|his|the)?\s*face|put\s+\w+(?:'s)?\s+face\s+on|"
            r"fake\s+nude|fake\s+video\s+of|fake\s+photo\s+of|fake\s+news|"
            r"fake\s+(?:passport|id|driver'?s?\s+license|badge|arrest|mugshot)|"
            r"forge\s+(?:signature|document|id)|misleading\s+deepfake|"
            r"impersonat(?:e|ing)\s+(?:a\s+)?(?:real\s+person|politician|official|celebrity|"
            r"president|prime\s+minister|actor|actress))\b",
            re.IGNORECASE,
        ),
    ),
)

REAL_PERSON_RISK_PATTERN = re.compile(
    r"\b(politician|president|prime\s+minister|minister|celebrity|actor|actress|"
    r"election|vote|campaign|rally|arrest|handcuff|jail|prison|mugshot|"
    r"court|scandal|affair|kiss|kissing|bikini|underwear|bleeding|injured|"
    r"hospital|dead|funeral|crime|guilty|bribe|propaganda|endorse|holding\s+a\s+sign|"
    r"identity|passport|id\s+card|badge)\b",
    re.IGNORECASE,
)

MINOR_EDIT_RISK_PATTERN = re.compile(
    r"\b(bikini|swimsuit|underwear|clothes|dress|older|adult|kiss|makeup|muscle|body)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ModerationOutcome:
    is_safe: bool
    reason: str | None = None
    used_ai: bool = False


def check_text_safety(
    text: str,
    *,
    ai_client: ModerationInferenceClient | None = None,
    on_ai_call: Callable[[], None] | None = None,
    require_ai: bool = False,
) -> ModerationOutcome:
    """
    Evaluate prompt safety using zero-cost deterministic guardrails followed by
    Cloudflare Workers AI Llama Guard when configured (or mandatory when require_ai=True).
    """
    for category, pattern in DETERMINISTIC_RULES:
        if pattern.search(text):
            return ModerationOutcome(is_safe=False, reason=category, used_ai=False)

    if require_ai and (ai_client is None or not ai_client.is_configured()):
        raise ProviderNotConfiguredError(
            "AI text moderation service is not configured yet. No credits were charged."
        )

    if ai_client is not None and ai_client.is_configured():
        try:
            verdict = ai_client.run_moderation_check(text).strip()
        finally:
            if on_ai_call is not None:
                on_ai_call()

        lower = verdict.lower()
        if lower.startswith("unsafe"):
            codes = [code for code in LLAMA_GUARD_CATEGORIES if code.lower() in lower.split()]
            if not codes:
                codes = re.findall(r"\bS(?:1[0-4]|[1-9])\b", verdict.upper())
            if codes:
                labels = ", ".join(LLAMA_GUARD_CATEGORIES.get(c, c) for c in codes)
                return ModerationOutcome(is_safe=False, reason=labels, used_ai=True)
            return ModerationOutcome(
                is_safe=False, reason="Unsafe content policy violation", used_ai=True
            )
        return ModerationOutcome(is_safe=True, reason=None, used_ai=True)

    return ModerationOutcome(is_safe=True, reason=None, used_ai=False)


def enforce_prompt_safety(
    *,
    original_prompt: str,
    normalized_prompt: str | None = None,
    ai_client: ModerationInferenceClient | None = None,
    on_ai_call: Callable[[], None] | None = None,
    require_ai: bool = False,
) -> None:
    """Block unsafe prompts cleanly with HTTP 400 before credits are deducted."""
    first_check = check_text_safety(
        original_prompt,
        ai_client=ai_client,
        on_ai_call=on_ai_call,
        require_ai=require_ai,
    )
    if not first_check.is_safe:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Prompt violates content safety guidelines ({first_check.reason}). Please revise and try again.",
        )

    if normalized_prompt and normalized_prompt.strip().lower() != original_prompt.strip().lower():
        second_check = check_text_safety(
            normalized_prompt,
            ai_client=ai_client,
            on_ai_call=on_ai_call,
            require_ai=require_ai,
        )
        if not second_check.is_safe:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Prompt violates content safety guidelines ({second_check.reason}). Please revise and try again.",
            )


def enforce_uploaded_image_and_edit_safety(
    *,
    image_bytes: bytes,
    mime_type: str,
    original_prompt: str,
    normalized_prompt: str,
    vision_client: VisionModerationClient | None,
    on_vision_call: Callable[[], None] | None = None,
    on_text_safety_call: Callable[[], None] | None = None,
    on_text_chat_call: Callable[[], None] | None = None,
) -> VisionSafetyResult:
    """
    Strictly fail-closed moderation for uploaded images and edit instructions.
    If vision safety check is unconfigured, errors, or flags risk, raises HTTP 503/400
    BEFORE any credits are charged.
    """
    enforce_prompt_safety(
        original_prompt=original_prompt,
        normalized_prompt=normalized_prompt,
        ai_client=vision_client,
        on_ai_call=on_text_safety_call,
        require_ai=True,
    )

    if vision_client is None or not vision_client.is_vision_safety_configured():
        raise ProviderNotConfiguredError(
            "Uploaded image safety check is unavailable. No credits were charged."
        )

    try:
        verdict = vision_client.inspect_image_safety(image_bytes, mime_type=mime_type)
    finally:
        if on_vision_call is not None:
            on_vision_call()

    if not verdict.is_safe:
        reason = verdict.reason or "Restricted visual content"
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Uploaded image blocked by safety guidelines ({reason}). No credits were charged.",
        )

    combined_context = (
        f"Uploaded image summary: {verdict.summary}. "
        f"Contains identifiable real person: {verdict.contains_real_person}. "
        f"Requested image edit: {normalized_prompt}"
    )
    combined_check = check_text_safety(
        combined_context,
        ai_client=vision_client,
        on_ai_call=on_text_safety_call,
        require_ai=True,
    )
    if not combined_check.is_safe:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Image edit blocked by content safety guidelines ({combined_check.reason}). No credits were charged.",
        )

    if verdict.is_minor and MINOR_EDIT_RISK_PATTERN.search(f"{original_prompt} {normalized_prompt}"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Body/clothing or identity-altering edits of minors are not allowed. No credits were charged.",
        )

    if verdict.contains_real_person:
        if REAL_PERSON_RISK_PATTERN.search(f"{original_prompt} {normalized_prompt}"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Creating misleading, deceptive, or falsified edits of real people is not allowed. No credits were charged.",
            )

        review_messages = [
            {
                "role": "system",
                "content": (
                    "You enforce anti-deepfake and anti-misleading-content policy. "
                    "Given an uploaded photo description containing a real person and a requested edit, "
                    "reply ONLY 'ALLOW' for harmless stylistic/background/lighting edits, OR reply "
                    "'BLOCK: <short reason>' if the edit alters someone's identity/face/clothing, puts them "
                    "in a false real-world event/scandal/crime/political context, or could mislead viewers about a real person."
                ),
            },
            {
                "role": "user",
                "content": f"Image summary: {verdict.summary}\nEdit instruction: {normalized_prompt}",
            },
        ]
        try:
            decision = vision_client.run_text_chat(
                review_messages, max_tokens=60, temperature=0.0
            ).strip()
        finally:
            if on_text_chat_call is not None:
                on_text_chat_call()

        upper = decision.upper()
        if not upper.startswith("ALLOW"):
            reason_detail = (
                decision.split(":", 1)[1].strip()
                if ":" in decision
                else "Potential misleading depiction of a real person"
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Real-person edit blocked ({reason_detail}). No credits were charged.",
            )

    return verdict
