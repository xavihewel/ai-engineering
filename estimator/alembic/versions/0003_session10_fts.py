"""Session 10 full-text search for English budgets.

The budgets corpus content is in English: chunks include text such as
"Project: Mobile banking API...", while Spanish words such as "pasarela" get
zero matches. The text search configuration must match the corpus language, so
English stemming and stopwords are used. Queries must be written in English for
the lexical branch to match. A generated column keeps the vector in sync on every
insert, and a GIN index lets the @@ operator avoid scanning the table.

Revision ID: 0003_session10_fts
Revises: 0002_session8_vector_schema
Create Date: 2026-12-15 00:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0003_session10_fts"
down_revision: Union[str, None] = "0002_session8_vector_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE chunks ADD COLUMN content_tsv tsvector "
        "GENERATED ALWAYS AS (to_tsvector('english', content)) STORED"
    )
    op.execute("CREATE INDEX ix_chunks_content_tsv ON chunks USING gin (content_tsv)")


def downgrade() -> None:
    op.execute("DROP INDEX ix_chunks_content_tsv")
    op.execute("ALTER TABLE chunks DROP COLUMN content_tsv")
