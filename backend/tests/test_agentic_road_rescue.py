import json
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_conversation_service
from app.core.config import Settings
from app.db.models import AgentExecutionRecord, RoadsideBooking, ServiceProvider, User, Vehicle
from app.repositories.audit_repository import AuditRepository
from app.repositories.conversation_repository import ConversationRepository
from app.services.action_service import ActionService
from app.services.conversation_service import ConversationService
from app.services.prompt_service import PromptService
from app.services.rag_service import RagService
from app.services.redis_memory import RedisAgentMemory
from tests.conftest import DeterministicBowEmbeddingProvider, FakeAIService, auth_headers_for


class FakeAgentAIService(FakeAIService):
    """Deterministic multi-step tool-calling AI double for agent tests."""

    def __init__(self, script: list[dict[str, Any]]) -> None:
        super().__init__()
        self.script = list(script)
        self.step_calls: list[list[dict[str, Any]]] = []

    async def generate_agent_step(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> dict[str, Any]:
        self.step_calls.append(messages)
        if self.script:
            return self.script.pop(0)
        return {"content": "Completed.", "tool_calls": []}


def _parse_sse(raw_text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for frame in raw_text.strip().split("\n\n"):
        if not frame.strip():
            continue
        event_name = "message"
        data_lines: list[str] = []
        for line in frame.splitlines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events


@pytest.mark.asyncio
async def test_agent_multi_step_booking_execution_and_sse_progress(
    client: AsyncClient,
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    test_settings: Settings,
):
    alice = seeded_users["alice"]
    provider = ServiceProvider(
        name="Rapid Battery Team",
        phone="+91-90000-11111",
        vehicle_number="TN-38-RR-0001",
        specialty_services=["battery", "towing"],
        city_area="Coimbatore",
        is_available=True,
        rating=4.9,
        eta_minutes=14,
    )
    vehicle = Vehicle(
        user_id=alice.id,
        make="Hyundai",
        model="Creta",
        year=2023,
        license_plate="TN-38-AB-1047",
        default_location="123 Main Street, Coimbatore",
    )
    db_session.add_all([provider, vehicle])
    await db_session.commit()

    fake_agent = FakeAgentAIService(
        [
            {
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "name": "find_nearby_mechanics",
                        "arguments": json.dumps(
                            {"location": "Coimbatore", "service_type": "battery"}
                        ),
                    }
                ],
            },
            {
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_2",
                        "name": "create_roadside_booking",
                        "arguments": json.dumps(
                            {
                                "service_type": "Battery Assistance",
                                "location": "123 Main Street, Coimbatore",
                            }
                        ),
                    }
                ],
            },
            {
                "content": "Battery assistance has been arranged for your Hyundai Creta.",
                "tool_calls": [],
            },
        ]
    )
    test_app = client._transport.app  # type: ignore[attr-defined]
    prev_convo = test_app.dependency_overrides.get(get_conversation_service)

    def _override_convo():
        convo_repo = ConversationRepository(db_session)
        audit_repo = AuditRepository(db_session)
        return ConversationService(
            convo_repo=convo_repo,
            audit_repo=audit_repo,
            rag_service=RagService(
                session=db_session,
                embedding_provider=DeterministicBowEmbeddingProvider(384),
                settings=test_settings,
            ),
            ai_service=fake_agent,  # type: ignore[arg-type]
            prompt_service=PromptService(),
            action_service=ActionService(convo_repo=convo_repo, audit_repo=audit_repo),
            settings=test_settings,
        )

    test_app.dependency_overrides[get_conversation_service] = _override_convo
    try:
        headers = auth_headers_for(alice, ["user"], test_settings)
        resp = await client.post(
            "/api/v1/chat/messages/stream",
            headers=headers,
            json={"message": "Find a mechanic near me and arrange battery assistance for my car."},
        )
        assert resp.status_code == 200
        events = _parse_sse(resp.text)
        names = [name for name, _ in events]
        assert "agent.started" in names
        assert "agent.thinking" in names
        assert "agent.planning" in names
        assert "tool.started" in names
        assert "tool.completed" in names
        assert "task.completed" in names
        assert "delta" in names
        assert "done" in names

        done_payload = dict(events)["done"]
        assert done_payload["booking_data"]["service_type"] == "Battery Assistance"
        assert done_payload["booking_data"]["status"] == "in_progress"

        bookings = (
            await db_session.execute(
                select(RoadsideBooking).where(RoadsideBooking.user_id == alice.id)
            )
        ).scalars().all()
        assert len(bookings) == 1
        assert bookings[0].booking_code == done_payload["booking_data"]["booking_code"]

        execs = (
            await db_session.execute(
                select(AgentExecutionRecord).where(AgentExecutionRecord.user_id == alice.id)
            )
        ).scalars().all()
        assert len(execs) == 1
        assert execs[0].tool_calls_count == 2
        assert execs[0].status == "completed"
    finally:
        if prev_convo is not None:
            test_app.dependency_overrides[get_conversation_service] = prev_convo
        else:
            test_app.dependency_overrides.pop(get_conversation_service, None)


@pytest.mark.asyncio
async def test_agent_cancellation_requires_explicit_confirmation(
    client: AsyncClient,
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    test_settings: Settings,
):
    alice = seeded_users["alice"]
    booking = RoadsideBooking(
        booking_code="RR-TEST-77",
        user_id=alice.id,
        service_type="Towing",
        location_text="Highway Exit 4",
        status="in_progress",
        eta_minutes=20,
    )
    db_session.add(booking)
    await db_session.commit()

    fake_agent = FakeAgentAIService(
        [
            {
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_cancel",
                        "name": "cancel_booking",
                        "arguments": json.dumps(
                            {"booking_code": "RR-TEST-77", "reason": "No longer needed"}
                        ),
                    }
                ],
            },
            {
                "content": "Please confirm below to cancel booking #RR-TEST-77.",
                "tool_calls": [],
            },
        ]
    )
    test_app = client._transport.app  # type: ignore[attr-defined]
    prev_convo = test_app.dependency_overrides.get(get_conversation_service)

    def _override_convo():
        convo_repo = ConversationRepository(db_session)
        audit_repo = AuditRepository(db_session)
        return ConversationService(
            convo_repo=convo_repo,
            audit_repo=audit_repo,
            rag_service=RagService(
                session=db_session,
                embedding_provider=DeterministicBowEmbeddingProvider(384),
                settings=test_settings,
            ),
            ai_service=fake_agent,  # type: ignore[arg-type]
            prompt_service=PromptService(),
            action_service=ActionService(convo_repo=convo_repo, audit_repo=audit_repo),
            settings=test_settings,
        )

    test_app.dependency_overrides[get_conversation_service] = _override_convo
    try:
        headers = auth_headers_for(alice, ["user"], test_settings)
        resp = await client.post(
            "/api/v1/chat/messages/stream",
            headers=headers,
            json={"message": "Cancel my booking RR-TEST-77"},
        )
        assert resp.status_code == 200
        events = _parse_sse(resp.text)
        assert any(name == "confirmation.required" for name, _ in events)
        done_payload = dict(events)["done"]
        action_id = done_payload["pending_action"]["action_id"]

        # Before confirmation, booking is still in_progress
        await db_session.refresh(booking)
        assert booking.status == "in_progress"

        confirm_resp = await client.post(
            f"/api/v1/chat/actions/{action_id}/confirm",
            headers=headers,
            json={"confirm": True},
        )
        assert confirm_resp.status_code == 200
        assert confirm_resp.json()["status"] == "executed"

        await db_session.refresh(booking)
        assert booking.status == "cancelled"
    finally:
        if prev_convo is not None:
            test_app.dependency_overrides[get_conversation_service] = prev_convo
        else:
            test_app.dependency_overrides.pop(get_conversation_service, None)


@pytest.mark.asyncio
async def test_agent_cross_user_isolation_and_duplicate_booking_idempotency(
    db_session: AsyncSession,
    seeded_users: dict[str, User],
):
    from app.core.exceptions import AuthorizationError
    from app.repositories.audit_repository import AuditRepository
    from app.repositories.user_repository import AuthenticatedUser
    from app.services.road_rescue_service import RoadRescueService

    alice = seeded_users["alice"]
    bob = seeded_users["bob"]
    auth_alice = AuthenticatedUser(
        id=alice.id,
        email=alice.email,
        full_name=alice.full_name,
        status="active",
        roles=["user"],
        permissions=["chat:use"],
    )
    auth_bob = AuthenticatedUser(
        id=bob.id,
        email=bob.email,
        full_name=bob.full_name,
        status="active",
        roles=["user"],
        permissions=["chat:use"],
    )

    svc = RoadRescueService(db_session, AuditRepository(db_session))
    b1 = await svc.create_roadside_booking(
        auth_alice,
        service_type="Battery",
        location="Main St",
        idempotency_key="idem-key-001",
    )
    b2 = await svc.create_roadside_booking(
        auth_alice,
        service_type="Battery",
        location="Main St",
        idempotency_key="idem-key-001",
    )
    assert b1["booking_code"] == b2["booking_code"]
    assert b2.get("idempotent_replay") is True

    with pytest.raises(AuthorizationError):
        await svc.get_booking_details(auth_bob, booking_code=b1["booking_code"])


@pytest.mark.asyncio
async def test_redis_agent_memory_bounds_and_user_isolation(test_settings: Settings):
    mem = RedisAgentMemory(
        Settings(
            app_env="test",
            jwt_secret_key=test_settings.jwt_secret_key,
            redis_url=None,
            agent_memory_max_messages=4,
            agent_session_ttl_seconds=60,
        )
    )
    for i in range(5):
        await mem.append_turn("user-a", "sess-1", f"cmd-{i}", f"ans-{i}")

    msgs_a = await mem.get_messages("user-a", "sess-1")
    msgs_b = await mem.get_messages("user-b", "sess-1")
    assert len(msgs_a) == 4
    assert msgs_b == []


@pytest.mark.asyncio
async def test_agent_prompt_config_rbac_and_versioning(
    client: AsyncClient,
    seeded_users: dict[str, User],
    test_settings: Settings,
):
    user_headers = auth_headers_for(seeded_users["alice"], ["user"], test_settings)
    admin_headers = auth_headers_for(seeded_users["admin"], ["admin"], test_settings)

    assert (await client.get("/api/v1/agent/prompt", headers=user_headers)).status_code == 403
    get_res = await client.get("/api/v1/agent/prompt", headers=admin_headers)
    assert get_res.status_code == 200

    upd = await client.put(
        "/api/v1/agent/prompt",
        headers=admin_headers,
        json={
            "name": "Road Rescue v2",
            "identity": "You are the Road Rescue AI Assistant v2.",
            "personality": "Calm and concise.",
            "capabilities": ["Check bookings", "Arrange towing"],
            "execution_policy": "Always verify tool results before answering.",
            "security_policy": "Never expose secrets or run raw SQL.",
            "response_format": "Concise markdown.",
            "max_iterations": 5,
        },
    )
    assert upd.status_code == 200
    assert upd.json()["version"] >= 1
    assert upd.json()["max_iterations"] == 5
