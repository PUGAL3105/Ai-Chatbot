import json
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.db.models import AgentExecutionRecord, Conversation, Message, RoadsideBooking, ServiceProvider, Vehicle
from tests.conftest import FakeAIService


def _parse_sse(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    cur = None
    for line in text.splitlines():
        if line.startswith("event: "):
            cur = line[len("event: "):].strip()
        elif line.startswith("data: ") and cur:
            events.append((cur, json.loads(line[len("data: "):])))
            cur = None
    return events


@pytest.mark.asyncio
async def test_universal_nl_frontend_action_open_chat_history(
    client: AsyncClient, db_session: AsyncSession, seeded_users, test_settings, monkeypatch
) -> None:
    alice = seeded_users["alice"]
    token = create_access_token(str(alice.id), ["user"], test_settings)

    call_idx = 0

    async def fake_step(self, messages, tools):
        nonlocal call_idx
        call_idx += 1
        if call_idx == 1:
            return {
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_ui_1",
                        "name": "trigger_frontend_action",
                        "arguments": json.dumps({"action": "OPEN_CHAT_HISTORY", "reason": "User asked to open chat history"}),
                    }
                ],
            }
        return {"content": "Opening your persisted chat history now.", "tool_calls": []}

    monkeypatch.setattr(FakeAIService, "generate_agent_step", fake_step, raising=False)

    res = await client.post(
        "/api/v1/chat/messages/stream",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "Please take me to my past chats."},
    )
    assert res.status_code == 200
    events = _parse_sse(res.text)
    ev_names = [n for n, _ in events]
    assert "agent.started" in ev_names
    assert "tool.completed" in ev_names
    done = dict(events)["done"]
    assert done["frontend_action"] == {
        "action": "OPEN_CHAT_HISTORY",
        "reason": "User asked to open chat history",
    }


@pytest.mark.asyncio
async def test_search_chat_history_and_user_isolation(
    client: AsyncClient, db_session: AsyncSession, seeded_users, test_settings, monkeypatch
) -> None:
    alice = seeded_users["alice"]
    bob = seeded_users["bob"]

    alice_convo = Conversation(user_id=alice.id, title="Battery jump start help")
    bob_convo = Conversation(user_id=bob.id, title="Bob secret battery tow")
    db_session.add_all([alice_convo, bob_convo])
    await db_session.flush()
    db_session.add_all(
        [
            Message(conversation_id=alice_convo.id, role="user", content="My battery died near RS Puram", status="completed"),
            Message(conversation_id=bob_convo.id, role="user", content="Bob private battery issue", status="completed"),
        ]
    )
    await db_session.commit()

    alice_token = create_access_token(str(alice.id), ["user"], test_settings)
    tool_outputs: list[str] = []
    call_idx = 0

    async def fake_step(self, messages, tools):
        nonlocal call_idx
        call_idx += 1
        if call_idx == 1:
            return {
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_hist_1",
                        "name": "search_chat_history",
                        "arguments": json.dumps({"query": "battery", "limit": 5}),
                    }
                ],
            }
        tool_outputs.append(messages[-1]["content"])
        return {"content": "Found your previous battery conversation.", "tool_calls": []}

    monkeypatch.setattr(FakeAIService, "generate_agent_step", fake_step, raising=False)

    res = await client.post(
        "/api/v1/chat/messages/stream",
        headers={"Authorization": f"Bearer {alice_token}"},
        json={"message": "Find my previous conversation about battery assistance."},
    )
    assert res.status_code == 200
    assert len(tool_outputs) == 1
    assert "Battery jump start help" in tool_outputs[0]
    assert "Bob secret battery tow" not in tool_outputs[0]


@pytest.mark.asyncio
async def test_get_last_failed_execution_tool(
    client: AsyncClient, db_session: AsyncSession, seeded_users, test_settings, monkeypatch
) -> None:
    alice = seeded_users["alice"]
    db_session.add(
        AgentExecutionRecord(
            user_id=alice.id,
            session_id="sess-failed-1",
            command_text="Track booking RR-MISSING",
            status="failed",
            steps=[{"event": "tool.failed", "detail": "Booking not found"}],
            tool_calls_count=1,
            error_message="Booking not found",
        )
    )
    await db_session.commit()

    token = create_access_token(str(alice.id), ["user"], test_settings)
    tool_outputs: list[str] = []
    call_idx = 0

    async def fake_step(self, messages, tools):
        nonlocal call_idx
        call_idx += 1
        if call_idx == 1:
            return {
                "content": "",
                "tool_calls": [{"id": "call_fail_1", "name": "get_last_failed_execution", "arguments": "{}"}],
            }
        tool_outputs.append(messages[-1]["content"])
        return {"content": "Your last unsuccessful request was 'Track booking RR-MISSING'.", "tool_calls": []}

    monkeypatch.setattr(FakeAIService, "generate_agent_step", fake_step, raising=False)

    res = await client.post(
        "/api/v1/chat/messages/stream",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "What went wrong with my last request?"},
    )
    assert res.status_code == 200
    assert "RR-MISSING" in tool_outputs[0]


@pytest.mark.asyncio
async def test_vehicle_update_requires_explicit_confirmation(
    client: AsyncClient, db_session: AsyncSession, seeded_users, test_settings, monkeypatch
) -> None:
    alice = seeded_users["alice"]
    vehicle = Vehicle(
        user_id=alice.id,
        make="Hyundai",
        model="Creta",
        year=2023,
        license_plate="TN-38-AB-1047",
        color="White",
        default_location="123 Main Street, Coimbatore",
    )
    db_session.add(vehicle)
    await db_session.commit()

    token = create_access_token(str(alice.id), ["user"], test_settings)
    call_idx = 0

    async def fake_step(self, messages, tools):
        nonlocal call_idx
        call_idx += 1
        if call_idx == 1:
            return {
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_veh_upd",
                        "name": "update_vehicle_details",
                        "arguments": json.dumps({"license_plate": "TN-38-ZZ-9999", "color": "Silver"}),
                    }
                ],
            }
        return {"content": "Please confirm updating your vehicle plate to TN-38-ZZ-9999.", "tool_calls": []}

    monkeypatch.setattr(FakeAIService, "generate_agent_step", fake_step, raising=False)

    res = await client.post(
        "/api/v1/chat/messages/stream",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "Update my vehicle plate to TN-38-ZZ-9999 and color to Silver."},
    )
    assert res.status_code == 200
    events = _parse_sse(res.text)
    assert "confirmation.required" in [n for n, _ in events]
    done = dict(events)["done"]
    action_id = done["pending_action"]["action_id"]

    # Vehicle in PostgreSQL MUST NOT be modified before confirmation
    await db_session.refresh(vehicle)
    assert vehicle.license_plate == "TN-38-AB-1047"

    # Confirm action
    conf = await client.post(
        f"/api/v1/chat/actions/{action_id}/confirm",
        headers={"Authorization": f"Bearer {token}"},
        json={"confirm": True},
    )
    assert conf.status_code == 200
    assert conf.json()["status"] == "executed"
    await db_session.refresh(vehicle)
    assert vehicle.license_plate == "TN-38-ZZ-9999"
    assert vehicle.color == "Silver"


@pytest.mark.asyncio
async def test_partial_multistep_failure_recovery_reports_truthfully(
    client: AsyncClient, db_session: AsyncSession, seeded_users, test_settings, monkeypatch
) -> None:
    alice = seeded_users["alice"]
    db_session.add(
        ServiceProvider(
            name="Arjun Kumar",
            phone="+91-98400-11223",
            vehicle_number="TN-38-RR-4012",
            specialty_services=["battery"],
            city_area="Coimbatore",
            is_available=True,
            rating=4.9,
            eta_minutes=15,
        )
    )
    await db_session.commit()

    token = create_access_token(str(alice.id), ["user"], test_settings)
    call_idx = 0

    async def fake_step(self, messages, tools):
        nonlocal call_idx
        call_idx += 1
        if call_idx == 1:
            return {
                "content": "",
                "tool_calls": [
                    {"id": "c1", "name": "find_nearby_mechanics", "arguments": json.dumps({"location": "Coimbatore"})},
                    {"id": "c2", "name": "get_booking_details", "arguments": json.dumps({"booking_code": "RR-NONEXISTENT"})},
                ],
            }
        return {
            "content": "Found Arjun Kumar near Coimbatore, but booking RR-NONEXISTENT was not found.",
            "tool_calls": [],
        }

    monkeypatch.setattr(FakeAIService, "generate_agent_step", fake_step, raising=False)

    res = await client.post(
        "/api/v1/chat/messages/stream",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "Find mechanics in Coimbatore and check booking RR-NONEXISTENT."},
    )
    assert res.status_code == 200
    events = _parse_sse(res.text)
    ev_names = [n for n, _ in events]
    assert "tool.completed" in ev_names
    assert "tool.failed" in ev_names
    assert "RR-NONEXISTENT" in dict(events)["delta"]["delta"]
