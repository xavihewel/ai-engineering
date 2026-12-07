"""HTTP layer for the embedding pipeline."""

from __future__ import annotations

import time

import structlog
from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_chunker, get_embedder
from app.embedding_pipeline.chunker import JSONStructuralChunker
from app.embedding_pipeline.embedder import OpenAIEmbedder
from app.embedding_pipeline.schemas import Budget, IngestRequest, IngestResponse
from app.persistence.async_database import get_async_session
from app.persistence.models import ChunkRow, DocumentRow

log = structlog.get_logger()
router = APIRouter(prefix="/embeddings", tags=["embeddings"])


@router.post("/ingest", response_model=IngestResponse)
async def ingest(
    request: IngestRequest,
    chunker: JSONStructuralChunker = Depends(get_chunker),
    embedder: OpenAIEmbedder | None = Depends(get_embedder),
    session: AsyncSession = Depends(get_async_session),
) -> IngestResponse | JSONResponse:
    """Persist a budget and its embedded chunks atomically."""
    started = time.perf_counter()
    if embedder is None:
        log.error("embeddings_ingest_failed", reason="embedder_unavailable")
        raise HTTPException(status_code=500, detail="Embedding service is not available.")

    try:
        async with session.begin():
            existing_id = await session.scalar(
                select(DocumentRow.id).where(DocumentRow.source_path == request.source_path).limit(1)
            )
            if existing_id is not None:
                return JSONResponse(
                    status_code=409,
                    content={"detail": "Document already ingested", "document_id": existing_id},
                )
            try:
                budget = Budget.model_validate(request.content)
            except ValidationError as exc:
                raise HTTPException(
                    status_code=422, detail=jsonable_encoder(exc.errors(), custom_encoder={ValueError: str})
                ) from exc

            document = DocumentRow(
                source_path=request.source_path,
                document_type=request.document_type,
                metadata_={
                    "budget_id": budget.budget_id,
                    "client_sector": budget.client_metadata.sector,
                    "year": budget.year,
                    "main_technology": budget.main_technology,
                },
            )
            session.add(document)
            await session.flush()
            chunks = chunker.chunk([budget])
            embedded = await run_in_threadpool(embedder.embed_many, chunks)
            if len(embedded) != len(chunks) or not embedded:
                raise ValueError("Embedding result does not match the input chunks")
            session.add_all([
                ChunkRow(
                    document_id=document.id,
                    chunk_type="budget_component",
                    content=chunk.text,
                    embedding=chunk.embedding,
                    metadata_={**chunk.metadata, "chunk_id": chunk.chunk_id},
                )
                for chunk in embedded
            ])
            document_id = document.id
            dimension = len(embedded[0].embedding)
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("embeddings_ingest_failed", error_type=type(exc).__name__)
        raise HTTPException(status_code=500, detail="Failed to ingest document.") from exc

    return IngestResponse(
        document_id=document_id,
        chunks_created=len(embedded),
        embedding_dimension=dimension,
        ingestion_time_ms=int((time.perf_counter() - started) * 1000),
    )
