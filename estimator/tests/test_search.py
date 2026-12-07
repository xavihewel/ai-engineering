"""HTTP and query tests for semantic search."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.dialects import postgresql

from app.dependencies import get_embedder
from app.persistence.async_database import get_async_session
from app.search.router import router

pytestmark = pytest.mark.asyncio


@pytest.fixture
def setup_search():
    app = FastAPI()
    app.include_router(router)
    embedder = Mock()
    embedder.embed_one.return_value = [0.1] * 1536
    rows = [
        SimpleNamespace(id=1, document_id=10, chunk_type="budget_component", content="first",
                        metadata_={"key": "first"}, distance=0.1),
        SimpleNamespace(id=2, document_id=11, chunk_type="budget_component", content="second",
                        metadata_={}, distance=0.4),
    ]
    session = Mock()
    session.execute = AsyncMock(return_value=Mock(all=Mock(return_value=rows)))
    app.dependency_overrides[get_embedder] = lambda: embedder
    app.dependency_overrides[get_async_session] = lambda: session
    return app, embedder, session


async def test_search_returns_ordered_results_and_limits_query(setup_search):
    app, embedder, session = setup_search
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/search", json={"query": "authentication", "k": 2})

    assert response.status_code == 200
    body = response.json()
    assert body["query"] == "authentication" and body["k"] == 2
    assert body["search_time_ms"] >= 0
    assert [row["chunk_id"] for row in body["results"]] == [1, 2]
    assert [row["distance"] for row in body["results"]] == [0.1, 0.4]
    assert body["results"][0]["metadata"] == {"key": "first"}
    embedder.embed_one.assert_called_once_with("authentication")
    stmt = session.execute.await_args.args[0]
    compiled = stmt.compile(dialect=postgresql.dialect())
    sql = str(compiled)
    assert sql.count("<=>") == 2
    assert "IS NOT NULL" in sql and "ORDER BY" in sql and "LIMIT" in sql
    assert compiled.params["param_1"] == 2


@pytest.mark.parametrize("k", [0, 51])
async def test_search_rejects_out_of_range_k(setup_search, k):
    app, embedder, session = setup_search
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/search", json={"query": "test", "k": k})
    assert response.status_code == 422
    embedder.embed_one.assert_not_called()
    session.execute.assert_not_awaited()


async def test_search_unavailable_embedder(setup_search):
    app, _, session = setup_search
    app.dependency_overrides[get_embedder] = lambda: None
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/search", json={"query": "test"})
    assert response.status_code == 500
    assert response.json() == {"detail": "Embedding service is not available."}
    session.execute.assert_not_awaited()


async def test_search_embedding_failure(setup_search):
    app, embedder, session = setup_search
    embedder.embed_one.side_effect = RuntimeError("private error")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/search", json={"query": "test"})
    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to generate embeddings."}
    session.execute.assert_not_awaited()
