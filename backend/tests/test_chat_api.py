import pytest
from httpx import AsyncClient

from app.core.config import Settings
from app.db.models import User
from tests.conftest import FakeAIService, auth_headers_for


@pytest.mark.asyncio
async def test_chat_messages_returns_answer_sources_and_validated_navigation(
    client: AsyncClient,
    seeded_users: dict[str, User],
    seeded_docs: dict,
    test_settings: Settings,
    fake_ai: FakeAIService,
):
    fake_ai.reply = (
        "Open the Reports page and select Download.\n"
        '<ui_directive>{"navigate_to": "reports", "proposed_action": null}</ui_directive>'
    )
    headers = auth_headers_for(seeded_users["alice"], ["user"], test_settings)

    resp = await client.post(
        "/api/v1/chat/messages",
        json={"conversation_id": None, "message": "Where can I download my report?"},
        headers=headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    assert data["conversation_id"]
    assert data["message_id"]
    assert data["answer"] == "Open the Reports page and select Download."
    assert data["suggested_navigation"] == {"route_key": "reports", "label": "Open Reports"}
    assert len(data["sources"]) >= 1
    assert data["sources"][0]["document_title"] == "User Guide"
    assert data["sources"][0]["page"] == 4


@pytest.mark.asyncio
async def test_chat_messages_strips_disallowed_navigation_route(
    client: AsyncClient,
    seeded_users: dict[str, User],
    seeded_docs: dict,
    test_settings: Settings,
    fake_ai: FakeAIService,
):
    fake_ai.reply = (
        "Here is some info.\n"
        '<ui_directive>{"navigate_to": "admin_secret_shell", "proposed_action": null}</ui_directive>'
    )
    headers = auth_headers_for(seeded_users["alice"], ["user"], test_settings)
    resp = await client.post(
        "/api/v1/chat/messages",
        json={"message": "How do reports work?"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["suggested_navigation"] is None


@pytest.mark.asyncio
async def test_action_proposal_requires_explicit_confirmation(
    client: AsyncClient,
    seeded_users: dict[str, User],
    seeded_docs: dict,
    test_settings: Settings,
    fake_ai: FakeAIService,
):
    fake_ai.reply = (
        "I can help you open a support ticket. Please confirm below.\n"
        '<ui_directive>{"navigate_to": null, "proposed_action": {"action_type": "create_support_ticket", '
        '"summary": "Unable to download my report", "category": "reports"}}</ui_directive>'
    )
    alice_headers = auth_headers_for(seeded_users["alice"], ["user"], test_settings)
    bob_headers = auth_headers_for(seeded_users["bob"], ["user"], test_settings)

    chat_resp = await client.post(
        "/api/v1/chat/messages",
        json={"message": "I cannot download my report, please contact support"},
        headers=alice_headers,
    )
    assert chat_resp.status_code == 200
    pending = chat_resp.json()["pending_action"]
    assert pending is not None
    assert pending["status"] == "pending"
    action_id = pending["action_id"]

    # Bob cannot confirm Alice's action
    bob_confirm = await client.post(
        f"/api/v1/chat/actions/{action_id}/confirm",
        json={"confirm": True},
        headers=bob_headers,
    )
    assert bob_confirm.status_code == 403

    # Alice confirms
    alice_confirm = await client.post(
        f"/api/v1/chat/actions/{action_id}/confirm",
        json={"confirm": True},
        headers=alice_headers,
    )
    assert alice_confirm.status_code == 200
    confirm_data = alice_confirm.json()
    assert confirm_data["status"] == "executed"
    assert confirm_data["result"]["ticket_id"].startswith("SUP-")

    # Double confirmation is rejected
    second_confirm = await client.post(
        f"/api/v1/chat/actions/{action_id}/confirm",
        json={"confirm": True},
        headers=alice_headers,
    )
    assert second_confirm.status_code == 422


@pytest.mark.asyncio
async def test_chat_status_endpoint(client: AsyncClient):
    resp = await client.get("/api/v1/chat/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "online"
    assert data["rag_enabled"] is True
    assert len(data["allowed_routes"]) == 5
