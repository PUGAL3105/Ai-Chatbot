import io
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.api.routes.documents import _sanitize_filename
from app.core.config import Settings, get_settings
from app.core.logging import redact_secrets
from app.core.security import create_access_token
from app.main import app
from app.services.ai_service import AIService


def _auth_headers(user_id, roles: list[str], settings: Settings) -> dict[str, str]:
    token = create_access_token(subject=str(user_id), roles=roles, settings=settings)
    return {"Authorization": f"Bearer {token}"}


def test_sanitize_filename_strips_traversal_and_control_chars():
    assert _sanitize_filename("../../etc/passwd.pdf") == "passwd.pdf"
    assert _sanitize_filename(r"C:\fakepath\policy\guide.docx") == "guide.docx"
    assert _sanitize_filename("clean\x00\nfile.pdf") == "cleanfile.pdf"
    assert _sanitize_filename("   ") == "document.pdf"


def test_redact_secrets_masks_credentials_and_tokens():
    raw = (
        "db=postgresql+asyncpg://postgres:supersecret@postgres:5432/chatbot "
        "redis=redis://:redispass@redis:6379/0 "
        "auth=Bearer eyJhbGciOiJIUzI1NiJ9.abc.def "
        "key=AIzaSyDummyKeyValue1234567890"
    )
    redacted = redact_secrets(raw)
    assert "supersecret" not in redacted
    assert "redispass" not in redacted
    assert "eyJhbGciOiJIUzI1NiJ9" not in redacted
    assert "AIzaSyDummyKeyValue1234567890" not in redacted
    assert "[REDACTED]" in redacted


@pytest.mark.asyncio
async def test_upload_rejects_oversized_and_bad_magic_bytes(
    client, seeded_users, test_settings
):
    admin_headers = _auth_headers(seeded_users["admin"].id, ["admin"], test_settings)

    resp_bad = await client.post(
        "/api/v1/documents/ingest",
        headers=admin_headers,
        data={"title": "Bad PDF", "access_scope": "user,admin"},
        files={"file": ("../../evil.pdf", b"NOT_A_PDF_HEADER", "application/pdf")},
    )
    assert resp_bad.status_code == 422

    small_settings = Settings(
        app_env="test",
        jwt_secret_key=test_settings.jwt_secret_key,
        max_request_body_bytes=1024,
    )
    prev_override = app.dependency_overrides.get(get_settings)
    app.dependency_overrides[get_settings] = lambda: small_settings
    try:
        oversized = b"%PDF-1.4\n" + b"A" * 2048
        resp_big = await client.post(
            "/api/v1/documents/ingest",
            headers=admin_headers,
            data={"title": "Too Big", "access_scope": "user,admin"},
            files={"file": ("big.pdf", io.BytesIO(oversized), "application/pdf")},
        )
        assert resp_big.status_code in (413, 422)
    finally:
        if prev_override is not None:
            app.dependency_overrides[get_settings] = prev_override
        else:
            app.dependency_overrides.pop(get_settings, None)


@pytest.mark.asyncio
async def test_rbac_blocks_non_admin_from_metrics_and_admin_docs(
    client, seeded_users, test_settings
):
    user_headers = _auth_headers(seeded_users["alice"].id, ["user"], test_settings)
    assert (await client.get("/api/v1/metrics")).status_code == 401
    assert (await client.get("/api/v1/metrics", headers=user_headers)).status_code == 403
    assert (
        await client.get("/api/v1/documents?include_obsolete=true", headers=user_headers)
    ).status_code == 403


@pytest.mark.asyncio
async def test_metrics_json_and_prometheus_and_stream_token_accounting(
    client, seeded_users, test_settings
):
    admin_headers = _auth_headers(seeded_users["admin"].id, ["admin"], test_settings)
    before = (await client.get("/api/v1/metrics", headers=admin_headers)).json()

    async def fake_stream(**_kwargs):
        yield SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content="Hello "))],
            usage=None,
        )
        yield SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content="world"))],
            usage=SimpleNamespace(prompt_tokens=11, completion_tokens=7),
        )

    cfg = Settings(
        app_env="test",
        jwt_secret_key=test_settings.jwt_secret_key,
        gemini_api_key="AIzaTestDummyKey12345",
        ai_model="gemini/gemini-3.5-flash-lite",
        allowed_ai_models="gemini/gemini-3.5-flash-lite",
    )
    service = AIService(settings=cfg)
    with patch("app.services.ai_service.acompletion", AsyncMock(side_effect=fake_stream)):
        chunks = [
            c async for c in service.stream_response([{"role": "user", "content": "hi"}])
        ]
    assert "".join(chunks) == "Hello world"

    after_resp = await client.get("/api/v1/metrics", headers=admin_headers)
    assert after_resp.status_code == 200
    after = after_resp.json()
    assert after["ai"]["requests_total"] >= before["ai"]["requests_total"] + 1
    assert after["ai"]["prompt_tokens_total"] >= before["ai"]["prompt_tokens_total"] + 11
    assert (
        after["ai"]["completion_tokens_total"]
        >= before["ai"]["completion_tokens_total"] + 7
    )

    prom_resp = await client.get(
        "/api/v1/metrics?format=prometheus", headers=admin_headers
    )
    assert prom_resp.status_code == 200
    assert "text/plain" in prom_resp.headers["content-type"]
    assert "chatbot_http_requests_total" in prom_resp.text
    assert "chatbot_ai_prompt_tokens_total" in prom_resp.text
