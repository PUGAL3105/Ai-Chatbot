import pytest
from httpx import AsyncClient

from app.core.config import Settings
from app.db.models import User
from tests.conftest import FakeAIService, auth_headers_for


@pytest.mark.asyncio
async def test_conversation_lifecycle_and_ownership_isolation(
    client: AsyncClient,
    seeded_users: dict[str, User],
    seeded_docs: dict,
    test_settings: Settings,
    fake_ai: FakeAIService,
):
    alice_headers = auth_headers_for(seeded_users["alice"], ["user"], test_settings)
    bob_headers = auth_headers_for(seeded_users["bob"], ["user"], test_settings)

    # Alice starts conversation
    r1 = await client.post(
        "/api/v1/chat/messages",
        json={"message": "How do I submit a service request?"},
        headers=alice_headers,
    )
    assert r1.status_code == 200
    convo_id = r1.json()["conversation_id"]
    msg_id = r1.json()["message_id"]

    # Alice continues conversation
    r2 = await client.post(
        "/api/v1/chat/messages",
        json={"conversation_id": convo_id, "message": "What statuses exist?"},
        headers=alice_headers,
    )
    assert r2.status_code == 200
    assert r2.json()["conversation_id"] == convo_id
    # Prior turn was passed in context
    assert len(fake_ai.calls[-1]) >= 4

    # Alice lists & loads conversation
    list_resp = await client.get("/api/v1/chat/conversations", headers=alice_headers)
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1
    assert list_resp.json()[0]["message_count"] == 4
    assert list_resp.json()[0]["last_message_preview"]
    assert list_resp.json()[0]["last_message_at"]

    # Alice renames conversation; Bob cannot rename it
    rename_resp = await client.patch(
        f"/api/v1/chat/conversations/{convo_id}",
        json={"title": "Service Request Help"},
        headers=alice_headers,
    )
    assert rename_resp.status_code == 200
    assert rename_resp.json()["title"] == "Service Request Help"

    bob_rename = await client.patch(
        f"/api/v1/chat/conversations/{convo_id}",
        json={"title": "Hacked Title"},
        headers=bob_headers,
    )
    assert bob_rename.status_code == 403

    detail_resp = await client.get(
        f"/api/v1/chat/conversations/{convo_id}", headers=alice_headers
    )
    assert detail_resp.status_code == 200
    assert len(detail_resp.json()["messages"]) == 4

    # Bob cannot read, append, feedback, or delete Alice's conversation
    assert (
        await client.get(f"/api/v1/chat/conversations/{convo_id}", headers=bob_headers)
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/chat/messages",
            json={"conversation_id": convo_id, "message": "Sneaky"},
            headers=bob_headers,
        )
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/chat/feedback",
            json={"message_id": msg_id, "feedback": "helpful"},
            headers=bob_headers,
        )
    ).status_code == 403
    assert (
        await client.delete(f"/api/v1/chat/conversations/{convo_id}", headers=bob_headers)
    ).status_code == 403

    # Alice submits feedback and deletes conversation
    fb_resp = await client.post(
        "/api/v1/chat/feedback",
        json={"message_id": msg_id, "feedback": "helpful"},
        headers=alice_headers,
    )
    assert fb_resp.status_code == 200
    assert fb_resp.json()["feedback"] == "helpful"

    del_resp = await client.delete(
        f"/api/v1/chat/conversations/{convo_id}", headers=alice_headers
    )
    assert del_resp.status_code == 204

    assert (
        await client.get(f"/api/v1/chat/conversations/{convo_id}", headers=alice_headers)
    ).status_code == 404
