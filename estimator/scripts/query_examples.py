#!/usr/bin/env python3
"""Run the examples: docker compose exec -T estimator python scripts/query_examples.py > output_examples.txt"""

import httpx

QUERIES = [
    ("Direct known component", "REST API development with JWT authentication for financial sector"),
    ("Semantic reformulation", "secure backend service with token-based access control for banking applications"),
    ("Out-of-domain", "mobile application for restaurant reservations"),
    ("Ambiguous", "integration with external system"),
    ("Very specific", "migration from monolith to microservices architecture using Kubernetes"),
]


def main() -> None:
    with httpx.Client(base_url="http://localhost:8000", timeout=60.0) as client:
        for number, (intent, query) in enumerate(QUERIES, start=1):
            response = client.post("/search", json={"query": query, "k": 5})
            response.raise_for_status()
            result = response.json()
            print(f"{number}. {intent} | {query} | {result['search_time_ms']} ms")
            for row in result["results"]:
                content = " ".join(row["content"].splitlines())[:120]
                print(
                    f"  chunk_id={row['chunk_id']} | distance={row['distance']:.4f} | "
                    f"type={row['chunk_type']} | {content}"
                )
            print()


if __name__ == "__main__":
    main()
