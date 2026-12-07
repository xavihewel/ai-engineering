"""Transaction and response tests for embedding ingestion."""
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app.embedding_pipeline.router import ingest
from app.embedding_pipeline.schemas import Chunk, EmbeddedChunk, IngestRequest
from app.persistence.models import ChunkRow, DocumentRow

pytestmark = pytest.mark.asyncio


class Session:
    def __init__(self, existing=None, fail_commit=False):
        self.existing, self.fail_commit = existing, fail_commit
        self.pending, self.committed = [], []
        self.rolled_back = False

    def begin(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        if exc_type or self.fail_commit:
            self.pending.clear()
            self.rolled_back = True
            if self.fail_commit and not exc_type:
                raise RuntimeError("commit failed")
        else:
            self.committed.extend(self.pending)

    async def scalar(self, query):
        return self.existing

    def add(self, row):
        self.pending.append(row)

    async def flush(self):
        self.pending[0].id = 42

    def add_all(self, rows):
        self.pending.extend(rows)


@pytest.fixture
def payload():
    return IngestRequest(source_path="budget.json", document_type="budget", content={
        "budget_id": "B1", "client_metadata": {"name": "Client", "sector": "finance", "country": "ES"},
        "project_summary": "Project", "main_technology": "Python", "year": 2024,
        "total_estimated_hours": 1, "components": [{"component_id": "C1", "name": "Feature",
            "description": "Work", "estimated_hours": 1, "complexity": "low"}],
    })


@pytest.fixture
def services():
    chunk = Chunk(chunk_id="B1::C1", text="text", metadata={"budget_id": "B1"}, token_count=1)
    chunker, embedder = Mock(), Mock()
    chunker.chunk.return_value = [chunk]
    embedder.embed_many.return_value = [EmbeddedChunk(**chunk.model_dump(), embedding=[0.0] * 1536)]
    return chunker, embedder


async def test_ingest_persists_document_and_chunks(payload, services):
    session = Session()
    result = await ingest(payload, *services, session)
    assert (result.document_id, result.chunks_created, result.embedding_dimension) == (42, 1, 1536)
    document, chunk = session.committed
    assert isinstance(document, DocumentRow) and document.metadata_["client_sector"] == "finance"
    assert isinstance(chunk, ChunkRow) and chunk.document_id == 42
    assert chunk.metadata_["chunk_id"] == "B1::C1"
    services[1].embed_many.assert_called_once_with(services[0].chunk.return_value)


async def test_duplicate_returns_conflict(payload, services):
    session = Session(existing=7)
    result = await ingest(payload, *services, session)
    assert result.status_code == 409 and b'"document_id":7' in result.body
    assert not session.committed


async def test_invalid_budget_returns_422(payload, services):
    payload.content = {}
    session = Session()
    with pytest.raises(HTTPException) as exc:
        await ingest(payload, *services, session)
    assert exc.value.status_code == 422
    assert session.rolled_back and not session.committed


@pytest.mark.parametrize("failure", ["embedder", "commit"])
async def test_failure_rolls_back_document(payload, services, failure):
    session = Session(fail_commit=failure == "commit")
    if failure == "embedder":
        services[1].embed_many.side_effect = RuntimeError("embedding failed")
    with pytest.raises(HTTPException) as exc:
        await ingest(payload, *services, session)
    assert exc.value.status_code == 500
    assert session.rolled_back and not session.committed


async def test_unavailable_embedder(payload, services):
    with pytest.raises(HTTPException) as exc:
        await ingest(payload, services[0], None, Session())
    assert exc.value.status_code == 500
