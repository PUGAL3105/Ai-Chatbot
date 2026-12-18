import asyncio
from collections import deque
from dataclasses import dataclass, field


@dataclass
class ObservabilityMetrics:
    """Thread/async-safe in-process metrics collector for latency, tokens, errors, and SSE."""

    total_requests: int = 0
    total_errors_4xx: int = 0
    total_errors_5xx: int = 0
    active_sse_streams: int = 0
    total_sse_streams: int = 0
    cancelled_sse_streams: int = 0
    ai_requests_total: int = 0
    ai_provider_errors: int = 0
    prompt_tokens_total: int = 0
    completion_tokens_total: int = 0
    cache_expiration_events: int = 0
    pg_restoration_events: int = 0
    last_successful_persistence_at: str | None = None
    _latencies_ms: deque[float] = field(default_factory=lambda: deque(maxlen=500))
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def record_request(self, status_code: int, latency_ms: float) -> None:
        async with self._lock:
            self.total_requests += 1
            self._latencies_ms.append(latency_ms)
            if 400 <= status_code < 500:
                self.total_errors_4xx += 1
            elif status_code >= 500:
                self.total_errors_5xx += 1

    async def sse_started(self) -> None:
        async with self._lock:
            self.active_sse_streams += 1
            self.total_sse_streams += 1

    async def sse_finished(self, cancelled: bool = False) -> None:
        async with self._lock:
            self.active_sse_streams = max(0, self.active_sse_streams - 1)
            if cancelled:
                self.cancelled_sse_streams += 1

    async def record_ai_completion(
        self, token_usage: dict[str, int] | None = None, failed: bool = False
    ) -> None:
        async with self._lock:
            self.ai_requests_total += 1
            if failed:
                self.ai_provider_errors += 1
            if token_usage:
                self.prompt_tokens_total += int(token_usage.get("prompt_tokens", 0))
                self.completion_tokens_total += int(
                    token_usage.get("completion_tokens", 0)
                )

    async def snapshot(self) -> dict:
        async with self._lock:
            lats = sorted(self._latencies_ms)
            avg_ms = round(sum(lats) / len(lats), 2) if lats else 0.0
            p95_idx = min(len(lats) - 1, int(len(lats) * 0.95)) if lats else 0
            p95_ms = round(lats[p95_idx], 2) if lats else 0.0
            return {
                "http": {
                    "total_requests": self.total_requests,
                    "errors_4xx": self.total_errors_4xx,
                    "errors_5xx": self.total_errors_5xx,
                    "avg_latency_ms": avg_ms,
                    "p95_latency_ms": p95_ms,
                },
                "sse": {
                    "active_streams": self.active_sse_streams,
                    "total_streams": self.total_sse_streams,
                    "cancelled_streams": self.cancelled_sse_streams,
                },
                "ai": {
                    "requests_total": self.ai_requests_total,
                    "provider_errors": self.ai_provider_errors,
                    "prompt_tokens_total": self.prompt_tokens_total,
                    "completion_tokens_total": self.completion_tokens_total,
                },
            }

    async def to_prometheus_text(self) -> str:
        snap = await self.snapshot()
        http = snap["http"]
        sse = snap["sse"]
        ai = snap["ai"]
        lines = [
            "# HELP chatbot_http_requests_total Total HTTP requests handled by this worker",
            "# TYPE chatbot_http_requests_total counter",
            f"chatbot_http_requests_total {http['total_requests']}",
            "# HELP chatbot_http_errors_4xx_total Total HTTP 4xx responses",
            "# TYPE chatbot_http_errors_4xx_total counter",
            f"chatbot_http_errors_4xx_total {http['errors_4xx']}",
            "# HELP chatbot_http_errors_5xx_total Total HTTP 5xx responses",
            "# TYPE chatbot_http_errors_5xx_total counter",
            f"chatbot_http_errors_5xx_total {http['errors_5xx']}",
            "# HELP chatbot_http_latency_avg_ms Rolling average HTTP latency in milliseconds",
            "# TYPE chatbot_http_latency_avg_ms gauge",
            f"chatbot_http_latency_avg_ms {http['avg_latency_ms']}",
            "# HELP chatbot_http_latency_p95_ms Rolling p95 HTTP latency in milliseconds",
            "# TYPE chatbot_http_latency_p95_ms gauge",
            f"chatbot_http_latency_p95_ms {http['p95_latency_ms']}",
            "# HELP chatbot_sse_active_streams Currently active SSE streams",
            "# TYPE chatbot_sse_active_streams gauge",
            f"chatbot_sse_active_streams {sse['active_streams']}",
            "# HELP chatbot_sse_total_streams Total SSE streams started",
            "# TYPE chatbot_sse_total_streams counter",
            f"chatbot_sse_total_streams {sse['total_streams']}",
            "# HELP chatbot_sse_cancelled_streams Total SSE streams cancelled",
            "# TYPE chatbot_sse_cancelled_streams counter",
            f"chatbot_sse_cancelled_streams {sse['cancelled_streams']}",
            "# HELP chatbot_ai_requests_total Total AI completions attempted",
            "# TYPE chatbot_ai_requests_total counter",
            f"chatbot_ai_requests_total {ai['requests_total']}",
            "# HELP chatbot_ai_provider_errors_total Total AI provider errors",
            "# TYPE chatbot_ai_provider_errors_total counter",
            f"chatbot_ai_provider_errors_total {ai['provider_errors']}",
            "# HELP chatbot_ai_prompt_tokens_total Total prompt tokens recorded",
            "# TYPE chatbot_ai_prompt_tokens_total counter",
            f"chatbot_ai_prompt_tokens_total {ai['prompt_tokens_total']}",
            "# HELP chatbot_ai_completion_tokens_total Total completion tokens recorded",
            "# TYPE chatbot_ai_completion_tokens_total counter",
            f"chatbot_ai_completion_tokens_total {ai['completion_tokens_total']}",
        ]
        return "\n".join(lines) + "\n"


metrics = ObservabilityMetrics()
