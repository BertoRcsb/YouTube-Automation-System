"""Complete API endpoint tests — ETAPA 10: API >= 90%."""

import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch, AsyncMock

from src.interfaces.api.main import app


@pytest.mark.unit
class TestAPIEndpoints:
    """Complete test suite for API endpoints."""

    @pytest.fixture
    def client(self):
        """Create API test client."""
        return TestClient(app)

    # ========================================================================
    # TEST: HEALTH CHECK ENDPOINT
    # ========================================================================

    def test_health_check_status_code(self, client):
        """Test health check returns 200."""
        response = client.get("/health")

        assert response.status_code == 200

    def test_health_check_response(self, client):
        """Test health check response structure."""
        response = client.get("/health")

        assert response.json() == {"status": "ok"}

    def test_health_check_content_type(self, client):
        """Test health check returns JSON."""
        response = client.get("/health")

        assert response.headers["content-type"] == "application/json"

    # ========================================================================
    # TEST: ROOT ENDPOINT
    # ========================================================================

    def test_root_status_code(self, client):
        """Test root endpoint returns 200."""
        response = client.get("/")

        assert response.status_code == 200

    def test_root_response_structure(self, client):
        """Test root endpoint response structure."""
        response = client.get("/")
        data = response.json()

        assert "name" in data
        assert "version" in data
        assert "endpoints" in data

    def test_root_response_values(self, client):
        """Test root endpoint response values."""
        response = client.get("/")
        data = response.json()

        assert data["name"] == "YouTube Automation System"
        assert data["version"] == "0.1.0"
        assert isinstance(data["endpoints"], dict)

    def test_root_endpoints_info(self, client):
        """Test root endpoint includes health check info."""
        response = client.get("/")
        data = response.json()

        assert "/health" in data["endpoints"]
        assert data["endpoints"]["/health"] == "Health check"

    def test_root_content_type(self, client):
        """Test root endpoint returns JSON."""
        response = client.get("/")

        assert response.headers["content-type"] == "application/json"

    # ========================================================================
    # TEST: API METADATA
    # ========================================================================

    def test_api_title(self):
        """Test API has correct title."""
        assert app.title == "YouTube Automation System"

    def test_api_version(self):
        """Test API has correct version."""
        assert app.version == "0.1.0"

    def test_api_description(self):
        """Test API has description."""
        assert "YouTube" in app.description
        assert "Automated" in app.description or "automated" in app.description

    # ========================================================================
    # TEST: ENDPOINT AVAILABILITY
    # ========================================================================

    def test_health_endpoint_available(self, client):
        """Test health endpoint is accessible."""
        response = client.get("/health")

        assert response.status_code == 200

    def test_root_endpoint_available(self, client):
        """Test root endpoint is accessible."""
        response = client.get("/")

        assert response.status_code == 200

    # ========================================================================
    # TEST: INVALID ENDPOINTS
    # ========================================================================

    def test_invalid_endpoint_returns_404(self, client):
        """Test invalid endpoint returns 404."""
        response = client.get("/invalid/endpoint")

        assert response.status_code == 404

    def test_invalid_method_returns_405(self, client):
        """Test invalid HTTP method returns 405."""
        response = client.post("/health")

        assert response.status_code == 405

    # ========================================================================
    # TEST: MULTIPLE REQUESTS
    # ========================================================================

    def test_health_check_idempotent(self, client):
        """Test health check is idempotent."""
        response1 = client.get("/health")
        response2 = client.get("/health")

        assert response1.json() == response2.json()

    def test_root_endpoint_idempotent(self, client):
        """Test root endpoint is idempotent."""
        response1 = client.get("/")
        response2 = client.get("/")

        assert response1.json() == response2.json()

    def test_multiple_health_checks(self, client):
        """Test multiple health checks in sequence."""
        for _ in range(5):
            response = client.get("/health")
            assert response.status_code == 200
            assert response.json()["status"] == "ok"

    # ========================================================================
    # TEST: RESPONSE TIMING
    # ========================================================================

    def test_health_check_response_time(self, client):
        """Test health check responds quickly."""
        import time

        start = time.time()
        response = client.get("/health")
        duration = time.time() - start

        assert response.status_code == 200
        # Health check should be very fast (< 1 second)
        assert duration < 1.0

    # ========================================================================
    # TEST: ENDPOINT METHODS
    # ========================================================================

    def test_health_check_only_get(self, client):
        """Test health check only accepts GET."""
        assert client.get("/health").status_code == 200
        assert client.post("/health").status_code == 405
        assert client.put("/health").status_code == 405
        assert client.delete("/health").status_code == 405

    def test_root_only_get(self, client):
        """Test root only accepts GET."""
        assert client.get("/").status_code == 200
        assert client.post("/").status_code == 405
        assert client.put("/").status_code == 405
        assert client.delete("/").status_code == 405

    # ========================================================================
    # TEST: API INITIALIZATION
    # ========================================================================

    def test_app_is_fastapi(self):
        """Test that app is a FastAPI instance."""
        from fastapi import FastAPI
        assert isinstance(app, FastAPI)

    def test_app_routes_registered(self):
        """Test that app has routes registered."""
        routes = [route.path for route in app.routes]

        assert "/" in routes
        assert "/health" in routes

    # ========================================================================
    # TEST: RESPONSE ENCODING
    # ========================================================================

    def test_health_response_valid_json(self, client):
        """Test health response is valid JSON."""
        response = client.get("/health")

        # This will raise if JSON is invalid
        data = response.json()
        assert isinstance(data, dict)

    def test_root_response_valid_json(self, client):
        """Test root response is valid JSON."""
        response = client.get("/")

        # This will raise if JSON is invalid
        data = response.json()
        assert isinstance(data, dict)

    # ========================================================================
    # TEST: HEADERS
    # ========================================================================

    def test_health_response_headers(self, client):
        """Test health response headers."""
        response = client.get("/health")

        assert "content-type" in response.headers
        assert "content-length" in response.headers

    def test_root_response_headers(self, client):
        """Test root response headers."""
        response = client.get("/")

        assert "content-type" in response.headers
        assert "content-length" in response.headers

    # ========================================================================
    # TEST: ERROR RESPONSES
    # ========================================================================

    def test_invalid_path_error_response(self, client):
        """Test 404 error response structure."""
        response = client.get("/api/nonexistent")

        assert response.status_code == 404
        # FastAPI returns error detail in 404
        assert "detail" in response.json()

    def test_method_not_allowed_error(self, client):
        """Test 405 error response."""
        response = client.post("/health")

        assert response.status_code == 405

    # ========================================================================
    # TEST: RESPONSE TYPES
    # ========================================================================

    def test_health_response_type(self, client):
        """Test health response data types."""
        response = client.get("/health")
        data = response.json()

        assert isinstance(data["status"], str)

    def test_root_response_types(self, client):
        """Test root response data types."""
        response = client.get("/")
        data = response.json()

        assert isinstance(data["name"], str)
        assert isinstance(data["version"], str)
        assert isinstance(data["endpoints"], dict)

    # ========================================================================
    # TEST: EDGE CASES
    # ========================================================================

    def test_trailing_slash_root(self, client):
        """Test root endpoint with/without trailing slash."""
        response_with_slash = client.get("/")
        response_without_slash = client.get("")

        assert response_with_slash.status_code == 200
        assert response_without_slash.status_code == 200

    def test_case_sensitivity(self, client):
        """Test endpoint case sensitivity."""
        # Endpoints should be case-sensitive in FastAPI
        response_lower = client.get("/health")
        response_upper = client.get("/HEALTH")

        assert response_lower.status_code == 200
        assert response_upper.status_code == 404

    # ========================================================================
    # TEST: RESPONSE CONSISTENCY
    # ========================================================================

    def test_health_consistency(self, client):
        """Test health response is consistent."""
        responses = [client.get("/health").json() for _ in range(3)]

        # All responses should be identical
        assert all(r == responses[0] for r in responses)

    def test_root_consistency(self, client):
        """Test root response structure is consistent."""
        responses = [client.get("/").json() for _ in range(3)]

        # All responses should be identical
        assert all(r == responses[0] for r in responses)

    # ========================================================================
    # TEST: STATUS CODE SEMANTICS
    # ========================================================================

    def test_successful_endpoints(self, client):
        """Test successful endpoints return 2xx status."""
        assert 200 <= client.get("/health").status_code < 300
        assert 200 <= client.get("/").status_code < 300

    def test_not_found_endpoints(self, client):
        """Test not found endpoints return 4xx status."""
        assert 400 <= client.get("/invalid").status_code < 500
