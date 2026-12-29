from pydantic import BaseModel, Field


class SupportedLanguageOut(BaseModel):
    code: str
    name: str
    native_name: str
    script: str
    tested: bool


class SupportedLanguagesResponse(BaseModel):
    languages: list[SupportedLanguageOut]


class PromptRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=1500)


class PromptAnalysisResponse(BaseModel):
    original_prompt: str
    normalized_prompt: str
    detected_language: str
    detected_language_name: str
    was_translated: bool
    used_ai_normalization: bool
    is_safe: bool
    moderation_reason: str | None = None
