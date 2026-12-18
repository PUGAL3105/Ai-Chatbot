import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def _prod_settings(**overrides) -> Settings:
    base = {
        "app_env": "production",
        "jwt_secret_key": "a-very-strong-production-secret-key-32-plus-chars",
        "gemini_api_key": "test-backend-only-key",
        "cors_origins": "https://rescue.example.org",
    }
    base.update(overrides)
    return Settings(**base)


def test_dev_settings_still_allow_localhost_cors() -> None:
    cfg = Settings(app_env="development")
    cfg.validate_startup()


@pytest.mark.parametrize(
    "bad_origins",
    [
        "",
        "*",
        "http://rescue.example.org",
        "https://localhost:5173",
        "https://127.0.0.1:5173",
        "https://<your-domain>",
    ],
)
def test_production_rejects_insecure_or_missing_cors_origins(bad_origins: str) -> None:
    cfg = _prod_settings(cors_origins=bad_origins)
    with pytest.raises(ValueError):
        cfg.validate_startup()


def test_production_accepts_explicit_https_origin() -> None:
    cfg = _prod_settings(cors_origins="https://rescue.example.org")
    cfg.validate_startup()


def test_cors_allows_configured_https_origin_and_rejects_unapproved() -> None:
    cfg = _prod_settings(cors_origins="https://rescue.example.org")
    app = create_app(cfg)
    client = TestClient(app)

    ok_preflight = client.options(
        "/api/v1/chat/status",
        headers={
            "Origin": "https://rescue.example.org",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "Authorization,Content-Type",
        },
    )
    assert ok_preflight.status_code == 200
    assert (
        ok_preflight.headers.get("access-control-allow-origin")
        == "https://rescue.example.org"
    )
    assert ok_preflight.headers.get("access-control-allow-credentials") == "true"
    assert "authorization" in (
        ok_preflight.headers.get("access-control-allow-headers") or ""
    ).lower()

    bad_preflight = client.options(
        "/api/v1/chat/status",
        headers={
            "Origin": "https://evil.example.net",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert bad_preflight.headers.get("access-control-allow-origin") is None


def test_hsts_header_only_emitted_for_production_https() -> None:
    prod_app = create_app(_prod_settings())
    prod_client = TestClient(prod_app)

    https_res = prod_client.get("/health", headers={"X-Forwarded-Proto": "https"})
    assert https_res.status_code == 200
    assert (
        https_res.headers.get("strict-transport-security")
        == "max-age=31536000; includeSubDomains"
    )
    assert https_res.headers.get("x-content-type-options") == "nosniff"
    assert https_res.headers.get("x-frame-options") == "DENY"

    http_res = prod_client.get("/health")
    assert http_res.headers.get("strict-transport-security") is None

    dev_app = create_app(Settings(app_env="development"))
    dev_client = TestClient(dev_app)
    dev_res = dev_client.get("/health", headers={"X-Forwarded-Proto": "https"})
    assert dev_res.headers.get("strict-transport-security") is None


def test_untrusted_public_client_cannot_spoof_forwarded_proto() -> None:
    from app.main import _is_trusted_proxy

    assert _is_trusted_proxy("127.0.0.1") is True
    assert _is_trusted_proxy("172.18.0.5") is True
    assert _is_trusted_proxy("10.0.0.2") is True
    assert _is_trusted_proxy("203.0.113.10") is False
    assert _is_trusted_proxy("8.8.8.8") is False
    assert _is_trusted_proxy(None) is False
