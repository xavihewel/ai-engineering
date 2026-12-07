"""Semantic search endpoint."""

import time

import structlog
from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_embedder
from app.embedding_pipeline.embedder import OpenAIEmbedder
from app.persistence.async_database import get_async_session
from app.persistence.models import ChunkRow
from app.search.schemas import SearchRequest, SearchResponse, SearchResult

log = structlog.get_logger()
router = APIRouter(tags=["search"])


@router.post("/search", response_model=SearchResponse)
async def search(
    request: SearchRequest,
    embedder: OpenAIEmbedder | None = Depends(get_embedder),
    session: AsyncSession = Depends(get_async_session),
) -> SearchResponse:
    started = time.perf_counter()
    if embedder is None:
        log.error("search_failed", reason="embedder_unavailable")
        raise HTTPException(status_code=500, detail="Embedding service is not available.")

    try:
        query_vector = await run_in_threadpool(embedder.embed_one, request.query)
    except Exception as exc:
        log.exception("search_failed", reason="embedding_error", error_type=type(exc).__name__)
        raise HTTPException(status_code=500, detail="Failed to generate embeddings.") from exc

    dist = ChunkRow.embedding.cosine_distance(query_vector)
    stmt = (
        select(
            ChunkRow.id,
            ChunkRow.document_id,
            ChunkRow.chunk_type,
            ChunkRow.content,
            ChunkRow.metadata_,
            dist.label("distance"),
        )
        .where(ChunkRow.embedding.is_not(None))
        .order_by(dist)
        .limit(request.k)
    )
    rows = (await session.execute(stmt)).all()
    results = [
        SearchResult(
            chunk_id=row.id,
            document_id=row.document_id,
            chunk_type=row.chunk_type,
            content=row.content,
            distance=row.distance,
            metadata=row.metadata_,
        )
        for row in rows
    ]
    return SearchResponse(
        query=request.query,
        k=request.k,
        search_time_ms=int((time.perf_counter() - started) * 1000),
        results=results,
    )
