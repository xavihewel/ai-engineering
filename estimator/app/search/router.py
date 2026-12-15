"""Search endpoint."""

import asyncio
import time

import structlog
from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.dependencies import get_embedder, get_reranker
from app.embedding_pipeline.embedder import OpenAIEmbedder
from app.persistence.async_database import get_async_session
from app.search.retrieval import EmbeddingError, hybrid_search, vector_search
from app.search.schemas import SearchRequest, SearchResponse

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

    settings = get_settings()
    mode = request.search_mode or settings.RETRIEVAL_SEARCH_MODE
    reranked = request.rerank if request.rerank is not None else settings.RERANKER_ENABLED
    recall_limit = settings.RETRIEVAL_CANDIDATE_POOL_SIZE if reranked else request.k
    if mode == "vector":
        try:
            query_vector = await run_in_threadpool(embedder.embed_one, request.query)
        except Exception as exc:
            log.exception("search_failed", reason="embedding_error", error_type=type(exc).__name__)
            raise HTTPException(status_code=500, detail="Failed to generate embeddings.") from exc
        results = await vector_search(session, query_vector, recall_limit)
    else:
        try:
            results = await hybrid_search(
                session, embedder, request.query, recall_limit,
                settings.RETRIEVAL_CANDIDATE_POOL_SIZE, settings.RRF_K,
            )
        except EmbeddingError as exc:
            cause = exc.__cause__ or exc
            log.exception("search_failed", reason="embedding_error", error_type=type(cause).__name__)
            raise HTTPException(status_code=500, detail="Failed to generate embeddings.") from exc
    candidate_pool_size = len(results)
    rerank_time_ms = None
    if reranked:
        rerank_started = time.perf_counter()
        scores = await asyncio.to_thread(
            get_reranker().score, request.query, [result.content for result in results]
        )
        ranked = sorted(zip(results, scores), key=lambda pair: pair[1], reverse=True)
        results = [
            result.model_copy(update={"rerank_score": score})
            for result, score in ranked[:request.k]
        ]
        rerank_time_ms = int((time.perf_counter() - rerank_started) * 1000)
    search_time_ms = int((time.perf_counter() - started) * 1000)
    log.info(
        "search_done", mode=mode, reranked=reranked, pool_size=candidate_pool_size,
        returned=len(results), search_time_ms=search_time_ms, rerank_time_ms=rerank_time_ms,
    )
    return SearchResponse(
        query=request.query,
        k=request.k,
        search_mode=mode,
        reranked=reranked,
        candidate_pool_size=candidate_pool_size,
        rerank_time_ms=rerank_time_ms,
        search_time_ms=search_time_ms,
        results=results,
    )
