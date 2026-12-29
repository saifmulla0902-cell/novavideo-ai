from dataclasses import dataclass
import json
import re
from typing import Protocol

from fastapi import HTTPException, status

from app.schemas.prompts import SupportedLanguageOut

SUPPORTED_LANGUAGES: tuple[SupportedLanguageOut, ...] = (
    SupportedLanguageOut(
        code="en", name="English", native_name="English", script="Latin", tested=True
    ),
    SupportedLanguageOut(
        code="hi", name="Hindi", native_name="हिन्दी", script="Devanagari", tested=True
    ),
    SupportedLanguageOut(
        code="hi-Latn",
        name="Hinglish",
        native_name="Hinglish (Hindi + English)",
        script="Latin",
        tested=True,
    ),
    SupportedLanguageOut(
        code="mr", name="Marathi", native_name="मराठी", script="Devanagari", tested=False
    ),
    SupportedLanguageOut(
        code="gu", name="Gujarati", native_name="ગુજરાતી", script="Gujarati", tested=False
    ),
    SupportedLanguageOut(
        code="bn", name="Bengali", native_name="বাংলা", script="Bengali", tested=False
    ),
    SupportedLanguageOut(
        code="ta", name="Tamil", native_name="தமிழ்", script="Tamil", tested=False
    ),
    SupportedLanguageOut(
        code="te", name="Telugu", native_name="తెలుగు", script="Telugu", tested=False
    ),
    SupportedLanguageOut(
        code="kn", name="Kannada", native_name="ಕನ್ನಡ", script="Kannada", tested=False
    ),
    SupportedLanguageOut(
        code="ml", name="Malayalam", native_name="മലയാളം", script="Malayalam", tested=False
    ),
    SupportedLanguageOut(
        code="pa", name="Punjabi", native_name="ਪੰਜਾਬੀ", script="Gurmukhi", tested=False
    ),
    SupportedLanguageOut(
        code="ur", name="Urdu", native_name="اردو", script="Arabic", tested=False
    ),
    SupportedLanguageOut(
        code="ar", name="Arabic", native_name="العربية", script="Arabic", tested=False
    ),
    SupportedLanguageOut(
        code="es", name="Spanish", native_name="Español", script="Latin", tested=False
    ),
    SupportedLanguageOut(
        code="fr", name="French", native_name="Français", script="Latin", tested=False
    ),
    SupportedLanguageOut(
        code="de", name="German", native_name="Deutsch", script="Latin", tested=False
    ),
    SupportedLanguageOut(
        code="ja", name="Japanese", native_name="日本語", script="Kana/Kanji", tested=False
    ),
    SupportedLanguageOut(
        code="ko", name="Korean", native_name="한국어", script="Hangul", tested=False
    ),
    SupportedLanguageOut(
        code="zh", name="Chinese", native_name="中文", script="Hanzi", tested=False
    ),
)

LANGUAGE_NAME_MAP = {lang.code: lang.name for lang in SUPPORTED_LANGUAGES}

STRONG_HINGLISH_WORDS = {
    "dikhao",
    "dikha",
    "banao",
    "bana",
    "banaye",
    "jahan",
    "raat",
    "subah",
    "shaam",
    "dheere",
    "beech",
    "khubsurat",
    "sundar",
    "chamak",
    "chamakti",
    "chamakta",
    "barish",
    "baadal",
    "aasmaan",
    "pahad",
    "shehar",
    "samundar",
    "paani",
    "ped",
    "phool",
    "ladka",
    "ladki",
    "gaadi",
    "sadak",
    "kare",
    "karo",
    "rha",
    "raha",
    "rahi",
    "rahe",
    "mein",
    "mere",
    "mera",
    "meri",
    "bahut",
    "chota",
    "bada",
    "neela",
    "laal",
    "peela",
    "safed",
    "kaala",
    "ek",
    "hai",
    "ho",
    "aur",
    "ke",
    "ki",
    "ka",
}

CLEAR_HINGLISH_WORDS = {
    "dikhao",
    "banao",
    "jahan",
    "dheere",
    "khubsurat",
    "raat",
    "beech",
    "chamakti",
    "chamakta",
    "barish",
    "shehar",
    "sadak",
    "pahad",
    "aasmaan",
}

MARATHI_MARKERS = ("आहे", "आहेत", "नाही", "माझ्या", "मला", "तुम्ही", "येथे", "मध्ये", "कसे", "वर", "झाले", "एका")
URDU_SPECIFIC_CHARS = set("ٹڈڑںےہھپچژگک")


class TextInferenceClient(Protocol):
    def is_configured(self) -> bool: ...
    def run_text_chat(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 350,
        temperature: float = 0.0,
    ) -> str: ...


@dataclass(frozen=True)
class NormalizedPromptResult:
    original_prompt: str
    normalized_prompt: str
    detected_language: str
    detected_language_name: str
    was_translated: bool
    used_ai_normalization: bool


def clean_prompt_text(prompt: str) -> str:
    """Trim whitespace and normalize line breaks while preserving user text."""
    cleaned = re.sub(r"\s+", " ", prompt.strip())
    if len(cleaned) < 3:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Prompt must be at least 3 characters long.",
        )
    if len(cleaned) > 1500:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Prompt must not exceed 1500 characters.",
        )
    return cleaned


def detect_language_heuristic(text: str) -> str:
    """Detect script-based languages and mixed Hinglish prompts deterministically."""
    if any("\u0A80" <= ch <= "\u0AFF" for ch in text):
        return "gu"
    if any("\u0A00" <= ch <= "\u0A7F" for ch in text):
        return "pa"
    if any("\u0980" <= ch <= "\u09FF" for ch in text):
        return "bn"
    if any("\u0B80" <= ch <= "\u0BFF" for ch in text):
        return "ta"
    if any("\u0C00" <= ch <= "\u0C7F" for ch in text):
        return "te"
    if any("\u0C80" <= ch <= "\u0CFF" for ch in text):
        return "kn"
    if any("\u0D00" <= ch <= "\u0D7F" for ch in text):
        return "ml"
    if any("\u0900" <= ch <= "\u097F" for ch in text):
        if any(marker in text for marker in MARATHI_MARKERS):
            return "mr"
        return "hi"
    if any("\u0600" <= ch <= "\u06FF" for ch in text):
        if any(ch in URDU_SPECIFIC_CHARS for ch in text):
            return "ur"
        return "ar"
    if any("\u3040" <= ch <= "\u30FF" for ch in text):
        return "ja"
    if any("\uAC00" <= ch <= "\uD7AF" for ch in text):
        return "ko"
    if any("\u4E00" <= ch <= "\u9FFF" for ch in text):
        return "zh"

    tokens = re.findall(r"[a-zA-Z]+", text.lower())
    strong_hits = [tok for tok in tokens if tok in STRONG_HINGLISH_WORDS]
    if len(strong_hits) >= 2 or any(tok in CLEAR_HINGLISH_WORDS for tok in tokens):
        return "hi-Latn"

    # Common European accent/function-word hints so LLM refines and translates accurately
    lower_spaced = f" {text.lower()} "
    if any(w in lower_spaced for w in (" una ", " con ", " noche ", " ciudad ", " sobre ")) or any(
        ch in text for ch in "¿¡ñáéíóúü"
    ):
        return "es"
    if any(w in lower_spaced for w in (" une ", " avec ", " dans ", " nuit ", " ville ")) or any(
        ch in text for ch in "àâçéèêëîïôùûüœ"
    ):
        return "fr"
    if any(w in lower_spaced for w in (" der ", " die ", " das ", " und ", " nacht ", " stadt ")) or any(
        ch in text for ch in "äöüß"
    ):
        return "de"

    return "en"


def language_display_name(code: str) -> str:
    return LANGUAGE_NAME_MAP.get(code, code.upper())


def _parse_normalization_json(raw: str, fallback_lang: str, original_prompt: str) -> tuple[str, str]:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    candidate = match.group(0) if match else cleaned
    try:
        parsed = json.loads(candidate)
    except ValueError:
        return fallback_lang, original_prompt

    if not isinstance(parsed, dict):
        return fallback_lang, original_prompt

    detected = parsed.get("detected_language")
    normalized = parsed.get("normalized_prompt")
    lang_code = (
        str(detected).strip()
        if isinstance(detected, str) and detected.strip()
        else fallback_lang
    )
    # Keep unambiguous script/Hinglish tag if LLM returned vague tag
    if fallback_lang in ("hi", "hi-Latn", "mr", "gu", "bn", "ta", "te", "kn", "ml", "pa", "ur", "ja", "ko", "zh") and lang_code == "en":
        lang_code = fallback_lang

    norm_text = (
        re.sub(r"\s+", " ", str(normalized).strip())
        if isinstance(normalized, str) and normalized.strip()
        else original_prompt
    )
    return lang_code, norm_text


def normalize_prompt(
    prompt: str,
    *,
    ai_client: TextInferenceClient | None = None,
) -> NormalizedPromptResult:
    """
    Detect prompt language and normalize non-English/mixed-language prompts to English
    using a free Workers AI model while preserving original prompt & creative intent.
    """
    original = clean_prompt_text(prompt)
    heuristic_lang = detect_language_heuristic(original)

    # Pure ASCII English skips extra LLM neurons and latency to protect the free daily pool.
    if heuristic_lang == "en" and original.isascii():
        return NormalizedPromptResult(
            original_prompt=original,
            normalized_prompt=original,
            detected_language="en",
            detected_language_name="English",
            was_translated=False,
            used_ai_normalization=False,
        )

    if ai_client is not None and ai_client.is_configured():
        system_msg = (
            "You are a multilingual prompt translator for an AI visual generator. "
            "Translate or normalize the user's prompt into clear, natural English visual phrasing. "
            "Do NOT change creative intent, subjects, camera directions, mood, lighting, or style, "
            "and do NOT invent unrelated objects. Handle mixed-language prompts such as Hinglish cleanly. "
            "Use one of these detected_language codes when appropriate: "
            "en, hi, hi-Latn, mr, gu, bn, ta, te, kn, ml, pa, ur, ar, es, fr, de, ja, ko, zh. "
            'Return ONLY valid JSON with keys "detected_language" and "normalized_prompt".'
        )
        user_msg = (
            f"Language hint: {heuristic_lang}\n"
            f"User prompt: {original}"
        )
        raw_reply = ai_client.run_text_chat(
            [
                {"role": "system", "content": system_msg},
                {"role": "user", "content": user_msg},
            ],
            max_tokens=320,
            temperature=0.0,
        )
        lang_code, normalized = _parse_normalization_json(raw_reply, heuristic_lang, original)
        return NormalizedPromptResult(
            original_prompt=original,
            normalized_prompt=normalized,
            detected_language=lang_code,
            detected_language_name=language_display_name(lang_code),
            was_translated=(normalized.lower() != original.lower()),
            used_ai_normalization=True,
        )

    return NormalizedPromptResult(
        original_prompt=original,
        normalized_prompt=original,
        detected_language=heuristic_lang,
        detected_language_name=language_display_name(heuristic_lang),
        was_translated=False,
        used_ai_normalization=False,
    )


def get_supported_languages() -> list[SupportedLanguageOut]:
    return list(SUPPORTED_LANGUAGES)
