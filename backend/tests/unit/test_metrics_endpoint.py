"""/metrics refreshes the DB and Redis health gauges itself.

The gauge values may be 0 here: tests have no PostgreSQL or Redis running. This test
only checks that /metrics answers and includes the health gauge.
"""

from __future__ import annotations

from httpx import AsyncClient


async def test_metrics_endpoint_includes_database_health(client: AsyncClient) -> None:
    response = await client.get("/metrics")

    assert response.status_code == 200
    assert "distribmin_database_healthy" in response.text
