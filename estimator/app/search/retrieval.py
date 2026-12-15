"""Vector, lexical, and hybrid search retrieval."""

import asyncio

import structlog
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.embedding_pipeline.embedder import OpenAIEmbedder
from app.persistence.models import ChunkRow
from app.search.fusion import reciprocal_rank_fusion
from app.search.schemas import SearchResult

log = structlog.get_logger()

# MUST match the generated column configuration in migration 0003.
TEXT_SEARCH_CONFIG = "english"


class EmbeddingError(Exception):
    """An embedding could not be generated for a search query."""


async def vector_search(
    session: AsyncSession, query_vector: list[float], limit: int
) -> list[SearchResult]:
    dist = ChunkRow.embedding.cosine_distance(query_vector)
    stmt = (
        select(
            ChunkRow.id, ChunkRow.document_id, ChunkRow.chunk_type,
            ChunkRow.content, ChunkRow.metadata_, dist.label("distance"),
        )
        .where(ChunkRow.embedding.is_not(None))
        .order_by(dist)
        .limit(limit)
    )
    rows = (await session.execute(stmt)).all()
    return [
        SearchResult(
            chunk_id=row.id, document_id=row.document_id, chunk_type=row.chunk_type,
            content=row.content, distance=row.distance, metadata=row.metadata_,
        )
        for row in rows
    ]


async def lexical_search(
    session: AsyncSession, query_text: str, limit: int
) -> list[SearchResult]:
    """Match any normalized term and rank chunks that match more terms higher.

    Natural-language project descriptions rarely contain every query term in
    one chunk, so AND searches returned zero hits. OR improves recall while
    ts_rank still favors chunks matching more terms.
    """
    stmt = text("""
        WITH normalized AS (
            SELECT plainto_tsquery(CAST(:cfg AS regconfig), :q) AS query
        ), search_query AS (
            SELECT CASE WHEN numnode(query) = 0 THEN query
                ELSE to_tsquery(
                    CAST(:cfg AS regconfig), replace(CAST(query AS text), ' & ', ' | ')
                )
            END AS query
            FROM normalized
        )
        SELECT chunks.id, chunks.document_id, chunks.chunk_type, chunks.content, chunks.metadata
        FROM chunks CROSS JOIN search_query
        WHERE numnode(search_query.query) > 0 AND content_tsv @@ search_query.query
        ORDER BY ts_rank(content_tsv, search_query.query) DESC
        LIMIT :limit
    """)
    rows = (await session.execute(
        stmt, {"cfg": TEXT_SEARCH_CONFIG, "q": query_text, "limit": limit}
    )).all()
    results = [
        SearchResult(
            chunk_id=row.id, document_id=row.document_id, chunk_type=row.chunk_type,
            content=row.content, distance=None, metadata=row.metadata,
        )
        for row in rows
    ]
    log.info("lexical_search_done", hits=len(results))
    return results


async def hybrid_search(
    session: AsyncSession, embedder: OpenAIEmbedder, query_text: str,
    limit: int, pool_size: int, rrf_k: int,
) -> list[SearchResult]:
    async def embed_query() -> list[float]:
        try:
            return await run_in_threadpool(embedder.embed_one, query_text)
        except Exception as exc:
            raise EmbeddingError from exc

    embedding_task = asyncio.create_task(embed_query())
    lexical_task = asyncio.create_task(lexical_search(session, query_text, pool_size))
    try:
        query_vector, lexical_results = await asyncio.gather(embedding_task, lexical_task)
    except BaseException:
        embedding_task.cancel()
        lexical_task.cancel()
        await asyncio.gather(embedding_task, lexical_task, return_exceptions=True)
        raise
    vector_results = await vector_search(session, query_vector, pool_size)
    vector_ranks = {result.chunk_id: rank for rank, result in enumerate(vector_results, 1)}
    lexical_ranks = {result.chunk_id: rank for rank, result in enumerate(lexical_results, 1)}
    by_id = {result.chunk_id: result for result in lexical_results}
    by_id.update({result.chunk_id: result for result in vector_results})
    fused = reciprocal_rank_fusion([list(vector_ranks), list(lexical_ranks)], k=rrf_k)
    results = [
        by_id[chunk_id].model_copy(update={
            "rrf_score": score,
            "vector_rank": vector_ranks.get(chunk_id),
            "lexical_rank": lexical_ranks.get(chunk_id),
        })
        for chunk_id, score in fused[:limit]
    ]
    log.info(
        "hybrid_search_done", vector_hits=len(vector_results), lexical_hits=len(lexical_results),
        overlap=len(vector_ranks.keys() & lexical_ranks.keys()), returned=len(results),
    )
    return results
