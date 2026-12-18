import asyncio
from collections.abc import AsyncIterator
import logging
import time
from dataclasses import dataclass
from typing import Any

import litellm
from litellm import acompletion

from app.core.config import Settings, get_settings
from app.core.exceptions import AIProviderConfigError, AIServiceUnavailableError
from app.core.metrics import metrics

logger = logging.getLogger(__name__)
litellm.drop_params = True

_TRANSIENT_ERRORS = tuple(
    cls
    for cls in (
        getattr(litellm, "Timeout", None),
        getattr(litellm, "RateLimitError", None),
        getattr(litellm, "APIConnectionError", None),
        getattr(litellm, "ServiceUnavailableError", None),
        getattr(litellm, "InternalServerError", None),
        TimeoutError,
        ConnectionError,
    )
    if cls is not None
)

_CONFIG_OR_AUTH_ERRORS = tuple(
    cls
    for cls in (
        getattr(litellm, "AuthenticationError", None),
        getattr(litellm, "PermissionDeniedError", None),
        getattr(litellm, "NotFoundError", None),
        getattr(litellm, "BadRequestError", None),
        getattr(litellm, "InvalidRequestError", None),
        getattr(litellm, "UnsupportedParamsError", None),
    )
    if cls is not None
)


@dataclass
class AIResult:
    content: str
    model_alias: str
    latency_ms: int
    token_usage: dict[str, int] | None = None


class AIService:
    """Centralized asynchronous LiteLLM service behind FastAPI."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def _resolve_model(self) -> str:
        model = self.settings.ai_model
        if not model:
            raise AIProviderConfigError("AI_MODEL is not configured on the server.")
        if model not in self.settings.allowed_models_list:
            raise AIProviderConfigError("Configured AI model is not in the server allow-list.")
        return model

    def _provider_kwargs(self, model: str) -> dict[str, Any]:
        provider = model.split("/", 1)[0].lower()
        kwargs: dict[str, Any] = {}
        if provider == "gemini":
            if not self.settings.gemini_api_key or "<" in self.settings.gemini_api_key:
                raise AIProviderConfigError("Gemini provider credentials are missing.")
            kwargs["api_key"] = self.settings.gemini_api_key
        elif provider == "openai":
            if not self.settings.openai_api_key or "<" in self.settings.openai_api_key:
                raise AIProviderConfigError("OpenAI provider credentials are missing.")
            kwargs["api_key"] = self.settings.openai_api_key
        elif provider == "anthropic":
            if not self.settings.anthropic_api_key or "<" in self.settings.anthropic_api_key:
                raise AIProviderConfigError("Anthropic provider credentials are missing.")
            kwargs["api_key"] = self.settings.anthropic_api_key
        elif provider == "ollama":
            if self.settings.ollama_api_base:
                kwargs["api_base"] = self.settings.ollama_api_base
        return kwargs

    @staticmethod
    def _extract_token_usage(response: Any) -> dict[str, int] | None:
        usage = getattr(response, "usage", None)
        if not usage:
            return None
        extracted: dict[str, int] = {}
        for field in ("prompt_tokens", "completion_tokens", "total_tokens"):
            val = getattr(usage, field, None)
            if isinstance(val, int):
                extracted[field] = val
        return extracted or None

    async def generate_response(self, messages: list[dict[str, str]]) -> AIResult:
        model = self._resolve_model()
        provider_kwargs = self._provider_kwargs(model)
        max_attempts = self.settings.ai_max_retries + 1
        start_time = time.monotonic()

        last_exc: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            try:
                response = await acompletion(
                    model=model,
                    messages=messages,
                    temperature=self.settings.ai_temperature,
                    max_tokens=self.settings.ai_max_output_tokens,
                    timeout=self.settings.ai_timeout_seconds,
                    **provider_kwargs,
                )
                choices = getattr(response, "choices", None)
                if not choices:
                    raise AIServiceUnavailableError(
                        "The assistant returned an empty response."
                    )
                content = getattr(choices[0].message, "content", None)
                if not isinstance(content, str) or not content.strip():
                    raise AIServiceUnavailableError(
                        "The assistant returned an empty response."
                    )

                latency_ms = int((time.monotonic() - start_time) * 1000)
                usage = self._extract_token_usage(response)
                await metrics.record_ai_completion(token_usage=usage, failed=False)
                logger.info(
                    "ai_completion_success model=%s latency_ms=%d attempt=%d",
                    model,
                    latency_ms,
                    attempt,
                )
                return AIResult(
                    content=content.strip(),
                    model_alias=model,
                    latency_ms=latency_ms,
                    token_usage=usage,
                )

            except _CONFIG_OR_AUTH_ERRORS as exc:
                await metrics.record_ai_completion(failed=True)
                logger.error(
                    "ai_provider_config_error model=%s error_type=%s",
                    model,
                    type(exc).__name__,
                )
                raise AIProviderConfigError() from exc

            except _TRANSIENT_ERRORS as exc:
                last_exc = exc
                logger.warning(
                    "ai_transient_error model=%s error_type=%s attempt=%d/%d",
                    model,
                    type(exc).__name__,
                    attempt,
                    max_attempts,
                )
                if attempt < max_attempts:
                    await asyncio.sleep(min(2.0 ** (attempt - 1) * 0.5, 4.0))
                    continue
                raise AIServiceUnavailableError() from exc

            except AIServiceUnavailableError:
                raise

            except Exception as exc:
                logger.error(
                    "ai_unexpected_error model=%s error_type=%s",
                    model,
                    type(exc).__name__,
                )
                raise AIServiceUnavailableError() from exc

        raise AIServiceUnavailableError() from last_exc

    async def generate_agent_step(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Execute a single bounded LiteLLM tool-calling turn with transient retry."""
        model = self._resolve_model()
        provider_kwargs = self._provider_kwargs(model)
        max_attempts = max(1, self.settings.ai_max_retries + 1)
        start_time = time.monotonic()
        last_exc: Exception | None = None

        for attempt in range(1, max_attempts + 1):
            try:
                response = await acompletion(
                    model=model,
                    messages=messages,
                    tools=tools,
                    tool_choice="auto",
                    temperature=self.settings.ai_temperature,
                    max_tokens=self.settings.ai_max_output_tokens,
                    timeout=self.settings.ai_timeout_seconds,
                    **provider_kwargs,
                )
                choice = response.choices[0]
                msg = choice.message
                content = getattr(msg, "content", None) or ""
                raw_calls = getattr(msg, "tool_calls", None) or []
                parsed_calls: list[dict[str, Any]] = []
                for idx, tc in enumerate(raw_calls):
                    fn = getattr(tc, "function", None)
                    tc_id = getattr(tc, "id", None) or f"call_{idx}"
                    if fn is not None:
                        parsed_calls.append(
                            {
                                "id": tc_id,
                                "name": getattr(fn, "name", ""),
                                "arguments": getattr(fn, "arguments", "{}"),
                            }
                        )
                usage = getattr(response, "usage", None)
                token_usage = (
                    {
                        "prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
                        "completion_tokens": int(
                            getattr(usage, "completion_tokens", 0) or 0
                        ),
                    }
                    if usage
                    else None
                )
                await metrics.record_ai_completion(token_usage=token_usage)
                raw_assistant_msg = (
                    msg.model_dump(exclude_none=True)
                    if hasattr(msg, "model_dump")
                    else None
                )
                return {
                    "content": content.strip() if isinstance(content, str) else "",
                    "tool_calls": parsed_calls,
                    "assistant_message": raw_assistant_msg,
                    "model": model,
                    "latency_ms": int((time.monotonic() - start_time) * 1000),
                    "token_usage": token_usage,
                }
            except _CONFIG_OR_AUTH_ERRORS as exc:
                await metrics.record_ai_completion(failed=True)
                logger.error(
                    "ai_agent_step_config_error model=%s error_type=%s",
                    model,
                    type(exc).__name__,
                )
                raise AIProviderConfigError() from exc
            except _TRANSIENT_ERRORS as exc:
                last_exc = exc
                logger.warning(
                    "ai_agent_step_transient_error model=%s error_type=%s attempt=%d/%d",
                    model,
                    type(exc).__name__,
                    attempt,
                    max_attempts,
                )
                if attempt < max_attempts:
                    await asyncio.sleep(min(2.0 ** (attempt - 1) * 0.5, 4.0))
                    continue
                await metrics.record_ai_completion(failed=True)
                raise AIServiceUnavailableError() from exc
            except Exception as exc:
                await metrics.record_ai_completion(failed=True)
                logger.error(
                    "ai_agent_step_error model=%s error_type=%s",
                    model,
                    type(exc).__name__,
                )
                raise AIServiceUnavailableError() from exc

        raise AIServiceUnavailableError() from last_exc

    async def stream_response(
        self, messages: list[dict[str, str]]
    ) -> AsyncIterator[str]:
        model = self._resolve_model()
        provider_kwargs = self._provider_kwargs(model)
        max_attempts = self.settings.ai_max_retries + 1
        start_time = time.monotonic()

        for attempt in range(1, max_attempts + 1):
            stream_resp: Any = None
            yielded_any = False
            token_usage: dict[str, int] | None = None
            try:
                stream_resp = await acompletion(
                    model=model,
                    messages=messages,
                    temperature=self.settings.ai_temperature,
                    max_tokens=self.settings.ai_max_output_tokens,
                    timeout=self.settings.ai_timeout_seconds,
                    stream=True,
                    **provider_kwargs,
                )
                async for chunk in stream_resp:
                    usage_obj = getattr(chunk, "usage", None)
                    if usage_obj is not None:
                        token_usage = {
                            "prompt_tokens": int(getattr(usage_obj, "prompt_tokens", 0) or 0),
                            "completion_tokens": int(
                                getattr(usage_obj, "completion_tokens", 0) or 0
                            ),
                        }
                    choices = getattr(chunk, "choices", None)
                    if not choices:
                        continue
                    delta = getattr(choices[0], "delta", None)
                    content = getattr(delta, "content", None) if delta else None
                    if isinstance(content, str) and content:
                        yielded_any = True
                        yield content

                if not yielded_any:
                    await metrics.record_ai_completion(failed=True)
                    raise AIServiceUnavailableError(
                        "The assistant returned an empty response."
                    )

                await metrics.record_ai_completion(token_usage=token_usage)
                latency_ms = int((time.monotonic() - start_time) * 1000)
                logger.info(
                    "ai_stream_success model=%s latency_ms=%d attempt=%d",
                    model,
                    latency_ms,
                    attempt,
                )
                return

            except asyncio.CancelledError:
                logger.info("ai_stream_cancelled model=%s", model)
                raise

            except _CONFIG_OR_AUTH_ERRORS as exc:
                await metrics.record_ai_completion(failed=True)
                logger.error(
                    "ai_provider_config_error model=%s error_type=%s",
                    model,
                    type(exc).__name__,
                )
                raise AIProviderConfigError() from exc

            except _TRANSIENT_ERRORS as exc:
                logger.warning(
                    "ai_stream_transient_error model=%s error_type=%s attempt=%d/%d yielded=%s",
                    model,
                    type(exc).__name__,
                    attempt,
                    max_attempts,
                    yielded_any,
                )
                # Never retry after chunks have already been sent to the client.
                if not yielded_any and attempt < max_attempts:
                    await asyncio.sleep(min(2.0 ** (attempt - 1) * 0.5, 4.0))
                    continue
                await metrics.record_ai_completion(failed=True)
                raise AIServiceUnavailableError() from exc

            except AIServiceUnavailableError:
                raise

            except Exception as exc:
                await metrics.record_ai_completion(failed=True)
                logger.error(
                    "ai_stream_unexpected_error model=%s error_type=%s",
                    model,
                    type(exc).__name__,
                )
                raise AIServiceUnavailableError() from exc

            finally:
                if stream_resp is not None:
                    aclose = getattr(stream_resp, "aclose", None)
                    if callable(aclose):
                        try:
                            await aclose()
                        except Exception:
                            pass
