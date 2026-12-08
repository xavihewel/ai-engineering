#!/usr/bin/env python3
"""Ingest the sample budgets through the running estimator API."""

import json
from pathlib import Path

import httpx

SAMPLE_PATH = Path(__file__).resolve().parent.parent / "data" / "budgets_sample.json"
SOURCE_PATH = "data/budgets_sample.json"


def main() -> int:
    with SAMPLE_PATH.open(encoding="utf-8") as sample_file:
        budgets = json.load(sample_file)

    ingested = skipped = failed = total_chunks = 0
    with httpx.Client(base_url="http://localhost:8000", timeout=60.0) as client:
        for budget in budgets:
            budget_id = budget["budget_id"]
            try:
                response = client.post(
                    "/embeddings/ingest",
                    json={
                        "source_path": f"{SOURCE_PATH}#{budget_id}",
                        "document_type": "historical_budget",
                        "content": budget,
                    },
                )
                if response.status_code == 200:
                    chunks = response.json()["chunks_created"]
                    ingested += 1
                    total_chunks += chunks
                    print(f"{budget_id}: ingested ({chunks} chunks)")
                elif response.status_code == 409:
                    skipped += 1
                    print(f"{budget_id}: already ingested")
                else:
                    failed += 1
                    print(f"{budget_id}: failed (HTTP {response.status_code}: {response.text})")
            except (httpx.RequestError, ValueError, KeyError) as exc:
                failed += 1
                print(f"{budget_id}: failed ({exc})")

    print(f"Summary: ingested={ingested}, skipped={skipped}, failed={failed}, chunks={total_chunks}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
