from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, AsyncIterator
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.db.models import AgentExecutionRecord, Conversation, Message
from app.repositories.audit_repository import AuditRepository
from app.repositories.user_repository import AuthenticatedUser
from app.services.action_service import ActionService
from app.services.ai_service import AIService
from app.services.memory_settings_service import MemorySettingsService
from app.services.prompt_config_service import PromptConfigService
from app.services.prompt_service import detect_prompt_injection, sanitize_untrusted_text
from app.services.redis_memory import RedisAgentMemory
from app.services.road_rescue_service import RoadRescueService
from app.services.tool_registry import ToolRegistry

logger = logging.getLogger(__name__)

_ACTION_COMMAND_RE = re.compile(
    r"\b(books?|bookings?|arrange|schedule|mechanics?|providers?|tow|towing|battery|jump|tire|puncture|"
    r"lockout|fuel|track|tracking|drivers?|eta|vehicles?|cars?|plates?|cancel|payments?|history|support|tickets?|"
    r"nearby|available|availability|profile|roadside|assistance)\b",
    re.IGNORECASE,
)

_TOOL_PROGRESS_LABELS: dict[str, str] = {
    "get_user_profile": "Checking your account profile",
    "get_user_vehicles": "Retrieving your vehicle information",
    "update_vehicle_details": "Updating your vehicle details",
    "find_nearby_mechanics": "Finding nearby mechanics",
    "check_service_availability": "Checking service availability",
    "create_roadside_booking": "Creating roadside assistance booking",
    "get_booking_details": "Retrieving booking details",
    "get_booking_history": "Retrieving booking history",
    "track_booking": "Tracking booking and mechanic status",
    "get_driver_details": "Retrieving assigned mechanic details",
    "cancel_booking": "Preparing booking cancellation",
    "get_payment_history": "Retrieving payment history",
    "create_support_request": "Preparing support ticket request",
    "search_chat_history": "Searching your chat history",
    "get_last_failed_execution": "Checking your last unsuccessful request",
    "trigger_frontend_action": "Opening requested application view",
}


def is_agentic_command(text: str) -> bool:
    return bool(_ACTION_COMMAND_RE.search(text or ""))


@dataclass
class AgentRunResult:
    answer: str
    steps: list[dict[str, Any]] = field(default_factory=list)
    tool_calls_count: int = 0
    booking_data: dict[str, Any] | None = None
    pending_action_spec: dict[str, Any] | None = None
    status: str = "completed"


class AgentOrchestrator:
    """Bounded tool-calling agent orchestrator with Redis short-term memory and SSE progress."""

    def __init__(
        self,
        session: AsyncSession,
        ai_service: AIService,
        audit_repo: AuditRepository,
        action_service: ActionService | None = None,
        memory: RedisAgentMemory | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.session = session
        self.ai_service = ai_service
        self.audit_repo = audit_repo
        self.action_service = action_service
        self.settings = settings or get_settings()
        self.memory = memory or RedisAgentMemory(self.settings)
        self.rescue = RoadRescueService(session, audit_repo)
        self.registry = ToolRegistry(self.rescue, action_service)
        self.prompt_config_svc = PromptConfigService(session, self.settings)

    async def _load_pg_history(
        self,
        user_id: UUID,
        session_id: str,
        current_command: str,
        limit: int,
    ) -> list[dict[str, str]]:
        try:
            convo_uuid = UUID(session_id)
        except ValueError:
            return []
        res = await self.session.execute(
            select(Message.role, Message.content)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(
                Conversation.id == convo_uuid,
                Conversation.user_id == user_id,
                Conversation.is_deleted.is_(False),
                Message.status == "completed",
            )
            .order_by(Message.created_at.asc())
        )
        rows = [
            {"role": role, "content": content}
            for role, content in res.all()
            if role in {"user", "assistant"} and content and content.strip()
        ]
        # Exclude the just-persisted current user turn so append_turn does not duplicate it
        if rows and rows[-1]["role"] == "user" and rows[-1]["content"] == current_command:
            rows = rows[:-1]
        return rows[-limit:]

    async def stream_execute(
        self,
        *,
        command: str,
        current_user: AuthenticatedUser,
        session_id: str,
        rag_context: str = "",
        request_id: str = "",
    ) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        """Execute natural-language command through bounded tool loop, yielding structured events."""
        user_id_str = str(current_user.id)
        t_start = time.monotonic()
        steps_log: list[dict[str, Any]] = []
        booking_data: dict[str, Any] | None = None
        pending_action_spec: dict[str, Any] | None = None
        frontend_action: dict[str, Any] | None = None
        tool_calls_count = 0

        exec_rec = AgentExecutionRecord(
            user_id=current_user.id,
            session_id=session_id,
            command_text=command[:2000],
            status="started",
            steps=[],
            tool_calls_count=0,
        )
        self.session.add(exec_rec)
        await self.session.flush()

        def _record_step(event: str, detail: str) -> tuple[str, dict[str, Any]]:
            entry = {"event": event, "detail": detail, "ts": round(time.monotonic() - t_start, 2)}
            steps_log.append(entry)
            return event, entry

        yield _record_step("agent.started", "Understanding your request")

        # Prompt-injection audit (never blocks normal commands, enforces strict system rules)
        inj_hits = detect_prompt_injection(command)
        if inj_hits:
            await self.audit_repo.record(
                event_type="prompt_injection_detected",
                resource_type="agent",
                resource_id=str(exec_rec.id),
                outcome="flagged",
                user_id=current_user.id,
                metadata={"rules": inj_hits},
            )

        prompt_cfg = await self.prompt_config_svc.get_active_config()
        max_iters = min(
            int(prompt_cfg.get("max_iterations", self.settings.agent_max_iterations)),
            self.settings.agent_max_iterations,
        )
        system_prompt = self.prompt_config_svc.compile_system_prompt(
            prompt_cfg, self.registry.describe_tools()
        )

        yield _record_step("agent.thinking", "Loading conversation memory and planning steps")
        mem_cfg = await MemorySettingsService(self.session, self.settings).get_settings()
        redis_enabled = bool(mem_cfg["redis_memory_enabled"])
        redis_ttl = int(mem_cfg["redis_inactivity_timeout_minutes"]) * 60
        max_cached = int(mem_cfg["max_cached_messages"])
        summary_ttl = int(mem_cfg["summary_ttl_minutes"]) * 60
        state_ttl = int(mem_cfg["task_state_ttl_minutes"]) * 60
        pending_ttl = int(mem_cfg["pending_action_ttl_minutes"]) * 60
        pg_restore_enabled = bool(mem_cfg["pg_restoration_enabled"])

        history: list[dict[str, str]] = []
        summary: str | None = None
        prior_state: dict[str, Any] | None = None

        if redis_enabled:
            history = await self.memory.get_messages(
                user_id_str, session_id, refresh_ttl_seconds=redis_ttl
            )
            summary = await self.memory.get_summary(
                user_id_str, session_id, refresh_ttl_seconds=summary_ttl
            )
            prior_state = await self.memory.get_state(
                user_id_str, session_id, refresh_ttl_seconds=state_ttl
            )
            if not history and pg_restore_enabled:
                pg_msgs = await self._load_pg_history(
                    current_user.id, session_id, command, max_cached
                )
                if pg_msgs:
                    history, restored = await self.memory.restore_messages(
                        user_id_str,
                        session_id,
                        pg_msgs,
                        max_messages=max_cached,
                        ttl_seconds=redis_ttl,
                    )
                    if restored:
                        await self.memory.record_cache_expiration()
                        await self.memory.record_pg_restoration()
        elif pg_restore_enabled:
            history = await self._load_pg_history(
                current_user.id, session_id, command, max_cached
            )

        messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        if summary:
            messages.append(
                {
                    "role": "system",
                    "content": f"Conversation summary so far: {sanitize_untrusted_text(summary)}",
                }
            )
        if prior_state:
            messages.append(
                {
                    "role": "system",
                    "content": f"Previous agent task state: {json.dumps(prior_state)}",
                }
            )
        for msg in history[-self.settings.conversation_context_messages :]:
            if msg.get("role") in {"user", "assistant"} and msg.get("content"):
                messages.append(
                    {
                        "role": msg["role"],
                        "content": sanitize_untrusted_text(msg["content"]),
                    }
                )

        safe_cmd = sanitize_untrusted_text(command)
        user_content = safe_cmd
        if rag_context.strip():
            user_content = (
                f"<approved_context>\n{rag_context}\n</approved_context>\n\n"
                f"User Command: {safe_cmd}"
            )
        messages.append({"role": "user", "content": user_content})
        openai_tools = self.registry.to_openai_tools()

        final_answer = ""
        try:
            for iteration in range(1, max_iters + 1):
                if time.monotonic() - t_start > self.settings.agent_execution_timeout_seconds:
                    raise TimeoutError("Agent execution timed out.")

                step_resp = await asyncio.wait_for(
                    self.ai_service.generate_agent_step(messages, openai_tools),
                    timeout=self.settings.ai_timeout_seconds,
                )
                tool_calls = step_resp.get("tool_calls") or []
                if not tool_calls:
                    final_answer = step_resp.get("content", "").strip()
                    break

                if iteration == 1:
                    yield _record_step(
                        "agent.planning",
                        f"Executing {len(tool_calls)} verified backend step(s)",
                    )

                # Append assistant tool_calls message (preserving provider fields like Gemini thought_signature)
                assistant_msg = step_resp.get("assistant_message")
                if isinstance(assistant_msg, dict) and assistant_msg.get("tool_calls"):
                    messages.append(assistant_msg)
                else:
                    messages.append(
                        {
                            "role": "assistant",
                            "content": step_resp.get("content") or None,
                            "tool_calls": [
                                {
                                    "id": tc["id"],
                                    "type": "function",
                                    "function": {
                                        "name": tc["name"],
                                        "arguments": (
                                            tc["arguments"]
                                            if isinstance(tc["arguments"], str)
                                            else json.dumps(tc["arguments"])
                                        ),
                                    },
                                }
                                for tc in tool_calls
                            ],
                        }
                    )

                for tc in tool_calls:
                    tool_name = str(tc.get("name", ""))
                    raw_args_val = tc.get("arguments", "{}")
                    try:
                        parsed_args = (
                            json.loads(raw_args_val)
                            if isinstance(raw_args_val, str)
                            else dict(raw_args_val or {})
                        )
                    except json.JSONDecodeError:
                        parsed_args = {}

                    label = _TOOL_PROGRESS_LABELS.get(
                        tool_name, f"Running {tool_name}"
                    )
                    yield _record_step("tool.started", label)

                    tool_spec = self.registry.get(tool_name)
                    if tool_spec and tool_spec.requires_confirmation:
                        if tool_name == "cancel_booking":
                            pending_action_spec = {
                                "action_type": "cancel_roadside_booking",
                                "summary": f"Cancel booking #{parsed_args.get('booking_code', '')}",
                                "category": "booking",
                                "booking_code": parsed_args.get("booking_code", ""),
                                "reason": parsed_args.get("reason", ""),
                            }
                        elif tool_name == "update_vehicle_details":
                            pending_action_spec = {
                                "action_type": "update_vehicle_details",
                                "summary": (
                                    f"Update vehicle {parsed_args.get('make', '')} "
                                    f"{parsed_args.get('model', '')} "
                                    f"{parsed_args.get('license_plate', '')}"
                                ).strip()
                                or "Update registered vehicle details",
                                "category": "vehicle",
                                **{
                                    k: v
                                    for k, v in parsed_args.items()
                                    if v is not None
                                },
                            }
                        else:
                            pending_action_spec = {
                                "action_type": "create_support_ticket",
                                "summary": parsed_args.get("summary", command[:200]),
                                "category": parsed_args.get("category", "roadside"),
                            }
                        if redis_enabled:
                            await self.memory.set_pending_action(
                                user_id_str,
                                session_id,
                                pending_action_spec,
                                ttl_seconds=pending_ttl,
                            )
                        yield _record_step(
                            "confirmation.required",
                            f"Confirmation required for {tool_name}",
                        )
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": json.dumps(
                                    {
                                        "ok": True,
                                        "requires_confirmation": True,
                                        "message": "Action staged for explicit user confirmation.",
                                    }
                                ),
                            }
                        )
                        continue

                    idem_key = f"{request_id or exec_rec.id}:{tool_name}:{iteration}"
                    try:
                        tool_out = await self.registry.execute(
                            tool_name, parsed_args, current_user, idem_key
                        )
                        tool_calls_count += 1
                        data = tool_out.get("data")
                        if isinstance(data, dict) and data.get("booking_code"):
                            booking_data = data
                        if isinstance(data, dict) and isinstance(data.get("frontend_action"), dict):
                            frontend_action = data["frontend_action"]
                        await self.audit_repo.record(
                            event_type="agent_tool_executed",
                            resource_type="tool",
                            resource_id=tool_name,
                            outcome="success",
                            user_id=current_user.id,
                            metadata={"iteration": iteration},
                        )
                        yield _record_step("tool.completed", f"Completed: {label}")
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": json.dumps(tool_out, default=str),
                            }
                        )
                    except AppError as exc:
                        await self.audit_repo.record(
                            event_type="agent_tool_failed",
                            resource_type="tool",
                            resource_id=tool_name,
                            outcome="failed",
                            user_id=current_user.id,
                            metadata={"error_code": exc.error_code},
                        )
                        yield _record_step("tool.failed", f"{label}: {exc.detail}")
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": json.dumps(
                                    {
                                        "ok": False,
                                        "error_code": exc.error_code,
                                        "detail": exc.detail,
                                    }
                                ),
                            }
                        )
                    except (ValueError, TypeError) as exc:
                        await self.audit_repo.record(
                            event_type="agent_tool_failed",
                            resource_type="tool",
                            resource_id=tool_name,
                            outcome="failed",
                            user_id=current_user.id,
                            metadata={"error_code": "invalid_tool_arguments"},
                        )
                        err_msg = str(exc)[:300]
                        yield _record_step("tool.failed", f"{label}: {err_msg}")
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": json.dumps(
                                    {
                                        "ok": False,
                                        "error_code": "invalid_tool_arguments",
                                        "detail": err_msg,
                                    }
                                ),
                            }
                        )

            if not final_answer:
                final_answer = (
                    "I reached the maximum number of execution steps for this request. "
                    "Please review the progress above or refine your command."
                )

            if redis_enabled:
                updated_history = await self.memory.append_turn(
                    user_id_str,
                    session_id,
                    command,
                    final_answer,
                    max_messages=max_cached,
                    ttl_seconds=redis_ttl,
                )
                if len(updated_history) > self.settings.conversation_context_messages:
                    older = updated_history[: -self.settings.conversation_context_messages]
                    snippets = [
                        f"{m['role']}: {m['content'][:120]}" for m in older[-4:]
                    ]
                    await self.memory.set_summary(
                        user_id_str,
                        session_id,
                        " | ".join(snippets),
                        ttl_seconds=summary_ttl,
                    )
                await self.memory.set_state(
                    user_id_str,
                    session_id,
                    {"last_status": "completed", "tool_calls_count": tool_calls_count},
                    ttl_seconds=state_ttl,
                )
            exec_rec.status = (
                "confirmation_required" if pending_action_spec else "completed"
            )
            exec_rec.steps = steps_log
            exec_rec.tool_calls_count = tool_calls_count
            exec_rec.completed_at = datetime.now(timezone.utc)
            await self.session.flush()

            yield _record_step("task.completed", "Task completed")
            yield (
                "agent.result",
                {
                    "answer": final_answer,
                    "steps": steps_log,
                    "tool_calls_count": tool_calls_count,
                    "booking_data": booking_data,
                    "pending_action_spec": pending_action_spec,
                    "frontend_action": frontend_action,
                },
            )

        except Exception as exc:
            if redis_enabled:
                await self.memory.set_state(
                    user_id_str,
                    session_id,
                    {"last_status": "failed", "error": str(exc)[:200]},
                    ttl_seconds=state_ttl,
                )
            exec_rec.status = "failed"
            exec_rec.steps = steps_log
            exec_rec.tool_calls_count = tool_calls_count
            exec_rec.error_message = str(exc)[:500]
            exec_rec.completed_at = datetime.now(timezone.utc)
            await self.session.flush()
            yield _record_step("task.failed", "Task execution failed")
            raise
