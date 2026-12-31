from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.rate_limit import enforce_prompt_rate_limit
from app.core.security import AuthenticatedUser, get_current_user
from app.db.session import get_db
from app.providers.base import ProviderExecutionError, ProviderQuotaError
from app.providers.cloudflare import CloudflareImageProvider
from app.schemas.prompts import (
    PromptAnalysisResponse,
    PromptEnhanceRequest,
    PromptEnhanceResponse,
    PromptRequest,
    SupportedLanguagesResponse,
)
from app.services.credit_service import (
    CF_NEURON_COSTS,
    check_cf_neuron_quota,
    record_cf_neuron_usage,
)
from app.services.moderation_service import check_text_safety
from app.services.prompt_service import (
    enhance_video_prompt,
    get_supported_languages,
    normalize_prompt,
)

router = APIRouter(tags=["prompts"])


def get_prompt_ai_client(settings: Settings = Depends(get_settings)) -> CloudflareImageProvider:
    return CloudflareImageProvider(settings)


def _analyze_impl(
    payload: PromptRequest,
    ai_client: CloudflareImageProvider,
    *,
    db: Session | None = None,
) -> PromptAnalysisResponse:
    if db is not None and ai_client.is_configured():
        check_cf_neuron_quota(db, additional_neurons=CF_NEURON_COSTS["text_safety"])

    def _track(category: str) -> None:
        if db is not None:
            record_cf_neuron_usage(db, category=category, neurons=CF_NEURON_COSTS[category])

    try:
        normalized = normalize_prompt(
            payload.prompt,
            ai_client=ai_client,
            media_type=payload.media_type,
        )
        if normalized.used_ai_normalization:
            _track("translation")

        safety_orig = check_text_safety(
            normalized.original_prompt,
            ai_client=ai_client,
            on_ai_call=lambda: _track("text_safety"),
        )
        safety_final = safety_orig
        if safety_orig.is_safe and normalized.was_translated:
            safety_final = check_text_safety(
                normalized.normalized_prompt,
                ai_client=ai_client,
                on_ai_call=lambda: _track("text_safety"),
            )
    except ProviderQuotaError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
    except ProviderExecutionError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    return PromptAnalysisResponse(
        original_prompt=normalized.original_prompt,
        normalized_prompt=normalized.normalized_prompt,
        detected_language=normalized.detected_language,
        detected_language_name=normalized.detected_language_name,
        was_translated=normalized.was_translated,
        used_ai_normalization=normalized.used_ai_normalization,
        is_safe=safety_final.is_safe,
        moderation_reason=safety_final.reason,
    )


@router.get("/languages/supported", response_model=SupportedLanguagesResponse)
def list_supported_languages() -> SupportedLanguagesResponse:
    """List languages handled by prompt detection and normalization."""
    return SupportedLanguagesResponse(languages=get_supported_languages())


@router.post(
    "/prompts/analyze",
    response_model=PromptAnalysisResponse,
    dependencies=[Depends(enforce_prompt_rate_limit)],
)
def analyze_prompt(
    payload: PromptRequest,
    _current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    ai_client: CloudflareImageProvider = Depends(get_prompt_ai_client),
) -> PromptAnalysisResponse:
    """Analyze language, faithful English translation, and safety of a draft prompt."""
    return _analyze_impl(payload, ai_client, db=db)


@router.post(
    "/prompts/normalize",
    response_model=PromptAnalysisResponse,
    dependencies=[Depends(enforce_prompt_rate_limit)],
)
def normalize_prompt_endpoint(
    payload: PromptRequest,
    _current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    ai_client: CloudflareImageProvider = Depends(get_prompt_ai_client),
) -> PromptAnalysisResponse:
    """Normalize multilingual prompt into English while preserving user intent."""
    return _analyze_impl(payload, ai_client, db=db)


@router.post(
    "/prompts/enhance",
    response_model=PromptEnhanceResponse,
    dependencies=[Depends(enforce_prompt_rate_limit)],
)
def enhance_prompt_endpoint(
    payload: PromptEnhanceRequest,
    _current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    ai_client: CloudflareImageProvider = Depends(get_prompt_ai_client),
) -> PromptEnhanceResponse:
    """Translate (if needed), check safety, and preview an optional motion-enhanced video prompt."""
    if ai_client.is_configured():
        check_cf_neuron_quota(
            db,
            additional_neurons=CF_NEURON_COSTS["text_safety"] + CF_NEURON_COSTS["prompt_enhance"],
        )

    def _track(category: str) -> None:
        record_cf_neuron_usage(db, category=category, neurons=CF_NEURON_COSTS[category])

    try:
        normalized = normalize_prompt(
            payload.prompt,
            ai_client=ai_client,
            media_type="video",
        )
        if normalized.used_ai_normalization:
            _track("translation")

        safety_orig = check_text_safety(
            normalized.original_prompt,
            ai_client=ai_client,
            on_ai_call=lambda: _track("text_safety"),
        )
        safety_final = safety_orig
        if safety_orig.is_safe and normalized.was_translated:
            safety_final = check_text_safety(
                normalized.normalized_prompt,
                ai_client=ai_client,
                on_ai_call=lambda: _track("text_safety"),
            )

        if not safety_final.is_safe:
            return PromptEnhanceResponse(
                original_prompt=normalized.original_prompt,
                normalized_prompt=normalized.normalized_prompt,
                enhanced_prompt=normalized.normalized_prompt,
                detected_language=normalized.detected_language,
                detected_language_name=normalized.detected_language_name,
                was_translated=normalized.was_translated,
                used_ai_normalization=normalized.used_ai_normalization,
                used_ai_enhancement=False,
                is_safe=False,
                moderation_reason=safety_final.reason,
            )

        enhanced_text, used_ai_enhancement = enhance_video_prompt(
            normalized.normalized_prompt,
            mode=payload.mode,
            ai_client=ai_client,
        )
        if used_ai_enhancement:
            _track("prompt_enhance")

        safety_enhanced = check_text_safety(
            enhanced_text,
            ai_client=ai_client,
            on_ai_call=lambda: _track("text_safety"),
        )
    except ProviderQuotaError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
    except ProviderExecutionError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    return PromptEnhanceResponse(
        original_prompt=normalized.original_prompt,
        normalized_prompt=normalized.normalized_prompt,
        enhanced_prompt=enhanced_text if safety_enhanced.is_safe else normalized.normalized_prompt,
        detected_language=normalized.detected_language,
        detected_language_name=normalized.detected_language_name,
        was_translated=normalized.was_translated,
        used_ai_normalization=normalized.used_ai_normalization,
        used_ai_enhancement=used_ai_enhancement and safety_enhanced.is_safe,
        is_safe=safety_enhanced.is_safe,
        moderation_reason=safety_enhanced.reason,
    )
