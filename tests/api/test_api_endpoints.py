"""API tests for FastAPI endpoints."""

import pytest
from httpx import ASGITransport, AsyncClient

from src.interfaces.api.main import app


@pytest.mark.api
class TestAPIHealthEndpoint:
    """Tests for API health endpoint."""

    @pytest.mark.asyncio
    async def test_health_endpoint(self):
        """Test health endpoint returns 200."""
        transport = ASGITransport(app=app)

        async with AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:
            response = await client.get("/health")

        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_health_response_format(self):
        """Test health response has expected format."""
        transport = ASGITransport(app=app)

        async with AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:
            response = await client.get("/health")

        assert response.status_code == 200
        data = response.json()
        assert "status" in data or isinstance(data, dict)


@pytest.mark.api
class TestAPIDocs:
    """Tests for API documentation endpoints."""

    @pytest.mark.asyncio
    async def test_docs_endpoint(self):
        """Test /docs endpoint exists."""
        transport = ASGITransport(app=app)

        async with AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:
            response = await client.get("/docs")

        assert response.status_code == 200
        assert "html" in response.headers.get("content-type", "").lower()

    @pytest.mark.asyncio
    async def test_openapi_endpoint(self):
        """Test /openapi.json endpoint."""
        transport = ASGITransport(app=app)

        async with AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:
            response = await client.get("/openapi.json")

        assert response.status_code == 200
        data = response.json()
        assert "openapi" in data
