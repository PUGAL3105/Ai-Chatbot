import pytest
from httpx import AsyncClient

from app.core.config import Settings
from app.db.models import User
from tests.conftest import auth_headers_for


@pytest.mark.asyncio
async def test_readiness_endpoint_reports_database_ok(client: AsyncClient):
    resp = await client.get("/health/ready")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ready"
    assert data["database"] == "ok"


@pytest.mark.asyncio
async def test_metrics_endpoint_requires_admin(
    client: AsyncClient, seeded_users: dict[str, User], test_settings: Settings
):
    # Unauthenticated -> 401
    assert (await client.get("/api/v1/metrics")).status_code == 401

    # Regular user -> 403
    user_h = auth_headers_for(seeded_users["alice"], ["user"], test_settings)
    assert (await client.get("/api/v1/metrics", headers=user_h)).status_code == 403

    # Admin -> 200 with structured observability sections
    admin_h = auth_headers_for(seeded_users["admin"], ["admin"], test_settings)
    resp = await client.get("/api/v1/metrics", headers=admin_h)
    assert resp.status_code == 200
    body = resp.json()
    assert "http" in body
    assert "sse" in body
    assert "ai" in body
