"""Measure retrieval precision and latency across four search configurations."""

import argparse
import json
import statistics
import time
import urllib.request

CONFIGS = {
    "A": {"search_mode": "vector", "rerank": False},
    "B": {"search_mode": "hybrid", "rerank": False},
    "C": {"search_mode": "vector", "rerank": True},
    "D": {"search_mode": "hybrid", "rerank": True},
}
TOP_K = 5
RUNS_PER_QUERY = 3
GOLDEN_PATH = "evals/golden_retrieval_s10.json"
RESULTS_PATH = "evals/results_retrieval_s10.json"


def precision_at_k(result_budget_ids, relevant, k):
    return sum(budget_id in relevant for budget_id in result_budget_ids[:k]) / k


def budget_id(result):
    metadata = result["metadata"]
    return metadata.get("budget_id") or metadata["chunk_id"].split("::")[0]


def search(base_url, query, config):
    payload = json.dumps({"query": query, "k": TOP_K, **config}).encode("utf-8")
    request = urllib.request.Request(
        base_url.rstrip("/") + "/search", data=payload,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    with urllib.request.urlopen(request, timeout=300) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--runs", type=int, default=RUNS_PER_QUERY)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be at least 1")

    with open(GOLDEN_PATH, encoding="utf-8") as file:
        golden = json.load(file)
    chunk_counts = golden.get("chunks_per_budget")
    ceilings = []
    if chunk_counts is not None:
        for query in golden["queries"]:
            relevant = set(query["relevant_budget_ids"])
            if not relevant.issubset(chunk_counts):
                raise ValueError(f"Missing chunk counts for {query['id']}")
            ceilings.append(min(TOP_K, sum(chunk_counts[item] for item in relevant)) / TOP_K)

    output = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "configs": CONFIGS,
        "runs_per_query": args.runs,
        "results": {},
    }
    summaries = []
    for name, config in CONFIGS.items():
        query_results = []
        for query in golden["queries"]:
            search(args.base_url, query["query"], config)  # Discard the warm-up.
            runs = []
            for run_number in range(1, args.runs + 1):
                response = search(args.base_url, query["query"], config)
                ids = [budget_id(result) for result in response["results"][:TOP_K]]
                relevant = set(query["relevant_budget_ids"])
                hits = sum(item in relevant for item in ids)
                precision = precision_at_k(ids, relevant, TOP_K)
                ceiling = (min(TOP_K, sum(chunk_counts[item] for item in relevant)) / TOP_K
                           if chunk_counts is not None else None)
                ceiling_text = f" ceiling={ceiling:.2f}" if ceiling is not None else ""
                print(f"{name} {query['id']} run {run_number}: {ids} hits={hits} precision={precision:.2f}{ceiling_text}")
                runs.append({"budget_ids": ids, "hits": hits, "precision_at_5": precision, "response": response})
            rerank_times = [run["response"]["rerank_time_ms"] for run in runs
                            if run["response"].get("rerank_time_ms") is not None]
            query_results.append({
                "query_id": query["id"],
                "ceiling": ceiling,
                "runs": runs,
                "mean_precision_at_5": statistics.mean(run["precision_at_5"] for run in runs),
                "median_latency_ms": statistics.median(run["response"]["search_time_ms"] for run in runs),
                "median_rerank_ms": statistics.median(rerank_times) if rerank_times else None,
            })
        output["results"][name] = query_results
        rerank_medians = [item["median_rerank_ms"] for item in query_results
                          if item["median_rerank_ms"] is not None]
        summaries.append((
            name, config, statistics.mean(item["mean_precision_at_5"] for item in query_results),
            statistics.median(item["median_latency_ms"] for item in query_results),
            statistics.median(rerank_medians) if rerank_medians else None,
        ))

    print("\n| Config | Search | Reranking | Precision@5 (mean) | Median latency (ms) | Median rerank (ms) |")
    print("| --- | --- | --- | ---: | ---: | ---: |")
    for name, config, precision, latency, rerank in summaries:
        rerank_text = f"{rerank:.1f}" if rerank is not None else "—"
        print(f"| {name} | {config['search_mode']} | {'Yes' if config['rerank'] else 'No'} | {precision:.3f} | {latency:.1f} | {rerank_text} |")
    if ceilings:
        print(f"\nMean precision@{TOP_K} ceiling: {statistics.mean(ceilings):.3f}")
    with open(RESULTS_PATH, "w", encoding="utf-8") as file:
        json.dump(output, file, indent=2, ensure_ascii=False)
        file.write("\n")
    print(f"\nRaw results saved to {RESULTS_PATH}")


if __name__ == "__main__":
    main()
