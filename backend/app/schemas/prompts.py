from typing import Literal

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
    media_type: Literal["image", "video"] = "image"


class PromptEnhanceRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=1500)
    mode: Literal["text_to_video", "image_to_video"] = "text_to_video"


class PromptAnalysisResponse(BaseModel):
    original_prompt: str
    normalized_prompt: str
    detected_language: str
    detected_language_name: str
    was_translated: bool
    used_ai_normalization: bool
    is_safe: bool
    moderation_reason: str | None = None


class PromptEnhanceResponse(BaseModel):
    original_prompt: str
    normalized_prompt: str
    enhanced_prompt: str
    detected_language: str
    detected_language_name: str
    was_translated: bool
    used_ai_normalization: bool
    used_ai_enhancement: bool
    is_safe: bool
    moderation_reason: str | None = None
