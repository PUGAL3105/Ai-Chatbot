from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import litellm
import pytest

from app.core.config import Settings
from app.core.exceptions import AIProviderConfigError, AIServiceUnavailableError
from app.services.ai_service import AIService


def _mock_litellm_response(content: str, prompt_tokens: int = 10, completion_tokens: int = 5):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        ),
    )


@pytest.mark.asyncio
async def test_ai_service_supports_configured_providers():
    provider_configs = [
        ("gemini/gemini-2.5-flash", {"gemini_api_key": "fake-gem-key"}),
        ("openai/gpt-4o-mini", {"openai_api_key": "fake-oai-key"}),
        ("anthropic/claude-3-5-sonnet-latest", {"anthropic_api_key": "fake-ant-key"}),
        ("ollama/llama3.1", {"ollama_api_base": "http://localhost:11434"}),
    ]
    for model_id, extra in provider_configs:
        settings = Settings(app_env="test", ai_model=model_id, **extra)
        service = AIService(settings=settings)
        with patch(
            "app.services.ai_service.acompletion",
            new=AsyncMock(return_value=_mock_litellm_response("Grounded reply")),
        ) as mock_call:
            result = await service.generate_response([{"role": "user", "content": "Hi"}])
            assert result.content == "Grounded reply"
            assert result.model_alias == model_id
            assert result.token_usage is not None
            assert mock_call.call_args.kwargs["model"] == model_id


@pytest.mark.asyncio
async def test_ai_service_rejects_disallowed_model():
    settings = Settings(
        app_env="test",
        ai_model="openai/unapproved-model",
        allowed_ai_models="gemini/gemini-2.5-flash",
        openai_api_key="fake-oai-key",
    )
    service = AIService(settings=settings)
    with pytest.raises(AIProviderConfigError):
        await service.generate_response([{"role": "user", "content": "Hello"}])


@pytest.mark.asyncio
async def test_ai_service_missing_api_key_fails_fast_without_retry():
    settings = Settings(app_env="test", ai_model="gemini/gemini-2.5-flash", gemini_api_key=None)
    service = AIService(settings=settings)
    with patch("app.services.ai_service.acompletion", new=AsyncMock()) as mock_call:
        with pytest.raises(AIProviderConfigError):
            await service.generate_response([{"role": "user", "content": "Hello"}])
        mock_call.assert_not_called()


@pytest.mark.asyncio
async def test_ai_service_retries_transient_timeout_then_succeeds():
    settings = Settings(
        app_env="test",
        ai_model="gemini/gemini-2.5-flash",
        gemini_api_key="fake-key",
        ai_max_retries=2,
    )
    service = AIService(settings=settings)
    mock_call = AsyncMock(
        side_effect=[
            litellm.Timeout(
                message="timed out", model="gemini/gemini-2.5-flash", llm_provider="gemini"
            ),
            _mock_litellm_response("Recovered answer"),
        ]
    )
    with patch("app.services.ai_service.acompletion", new=mock_call):
        with patch("app.services.ai_service.asyncio.sleep", new=AsyncMock()):
            result = await service.generate_response([{"role": "user", "content": "Hi"}])
            assert result.content == "Recovered answer"
            assert mock_call.call_count == 2


@pytest.mark.asyncio
async def test_ai_service_does_not_retry_authentication_error():
    settings = Settings(
        app_env="test",
        ai_model="gemini/gemini-2.5-flash",
        gemini_api_key="bad-key",
        ai_max_retries=3,
    )
    service = AIService(settings=settings)
    mock_call = AsyncMock(
        side_effect=litellm.AuthenticationError(
            message="invalid key", model="gemini/gemini-2.5-flash", llm_provider="gemini"
        )
    )
    with patch("app.services.ai_service.acompletion", new=mock_call):
        with pytest.raises(AIProviderConfigError):
            await service.generate_response([{"role": "user", "content": "Hi"}])
        assert mock_call.call_count == 1


@pytest.mark.asyncio
async def test_ai_service_empty_response_raises_unavailable():
    settings = Settings(
        app_env="test",
        ai_model="gemini/gemini-2.5-flash",
        gemini_api_key="fake-key",
    )
    service = AIService(settings=settings)
    with patch(
        "app.services.ai_service.acompletion",
        new=AsyncMock(return_value=_mock_litellm_response("   ")),
    ):
        with pytest.raises(AIServiceUnavailableError):
            await service.generate_response([{"role": "user", "content": "Hi"}])
