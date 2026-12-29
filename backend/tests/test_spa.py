"""Tests for single-origin SPA static serving (Task L6b)."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import register_spa_routes
from app.routers.auth import router as auth_router
from app.routers.inventory import router as inventory_router


def _build_test_app(dist_dir):
    test_app = FastAPI(title="SPA Test App")
    test_app.include_router(auth_router)
    test_app.include_router(inventory_router)

    @test_app.get("/health")
    def health():
        return {"status": "ok", "service": "galaxy-autoparts-api"}

    register_spa_routes(test_app, dist_dir)
    return test_app


def test_spa_serves_assets_and_fallback_without_swallowing_api_or_docs(tmp_path):
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    (tmp_path / "index.html").write_text("<html><body>SPA_INDEX</body></html>", encoding="utf-8")
    (assets_dir / "app.js").write_text("console.log('ok');", encoding="utf-8")
    (assets_dir / "app.css").write_text("body { margin: 0; }", encoding="utf-8")

    with TestClient(_build_test_app(tmp_path)) as c:
        # /health preserved
        health = c.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok", "service": "galaxy-autoparts-api"}

        # /docs and /openapi.json preserved
        assert c.get("/docs").status_code == 200
        assert c.get("/openapi.json").status_code == 200

        # Unknown /api/* returns JSON 404, not index.html
        missing_api = c.get("/api/does-not-exist")
        assert missing_api.status_code == 404
        assert "SPA_INDEX" not in missing_api.text
        assert missing_api.headers["content-type"].startswith("application/json")

        # Static assets served with correct content types
        js = c.get("/assets/app.js")
        assert js.status_code == 200
        assert "javascript" in js.headers["content-type"]
        assert "console.log('ok');" in js.text

        css = c.get("/assets/app.css")
        assert css.status_code == 200
        assert "text/css" in css.headers["content-type"]

        # SPA route falls back to index.html
        spa = c.get("/inventory/reorder")
        assert spa.status_code == 200
        assert "text/html" in spa.headers["content-type"]
        assert "SPA_INDEX" in spa.text

        # Path traversal attempt blocked
        traversal = c.get("/%2e%2e/secret.txt")
        assert traversal.status_code == 404 or "SPA_INDEX" in traversal.text


def test_app_without_dist_dir_still_serves_health(tmp_path):
    missing = tmp_path / "no-such-dist"
    registered = register_spa_routes(_build_test_app(missing), missing)
    assert registered is False

    with TestClient(_build_test_app(missing)) as c:
        assert c.get("/health").status_code == 200
        assert c.get("/api/does-not-exist").status_code == 404
