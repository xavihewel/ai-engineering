"""Request and response models for search."""

from typing import Literal

from pydantic import BaseModel, Field


class SearchRequest(BaseModel):
    query: str = Field(min_length=1)
    k: int = Field(default=5, ge=1, le=50)
    search_mode: Literal["vector", "hybrid"] | None = None
    rerank: bool | None = None


class SearchResult(BaseModel):
    chunk_id: int
    document_id: int
    chunk_type: str
    content: str
    distance: float | None
    metadata: dict
    rrf_score: float | None = None
    vector_rank: int | None = None
    lexical_rank: int | None = None
    rerank_score: float | None = None


class SearchResponse(BaseModel):
    query: str
    k: int
    search_mode: str
    reranked: bool
    candidate_pool_size: int
    rerank_time_ms: int | None = None
    search_time_ms: int
    results: list[SearchResult]
