"""Evaluación de la recuperación: hit rate@k y MRR sobre un conjunto de preguntas etiquetadas.

Uso:
    python -m evals.run_retrieval_eval                 # proveedor configurado en .env
    LLM_PROVIDER=fake python -m evals.run_retrieval_eval --min-hit-rate 0.8   # como en CI

Sale con código 1 si el hit rate queda por debajo del umbral: así una regresión
del RAG (cambio de chunking, de embeddings, de prompt de búsqueda...) rompe el build.
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from app.config import get_settings
from app.llm.factory import build_provider
from app.rag.ingest import ingest_documents, load_documents
from app.rag.pipeline import RAGPipeline, load_prompt
from app.rag.store import VectorStore
from app.security import all_roles

EVAL_FILE = Path(__file__).parent / "retrieval_set.jsonl"


async def run(k: int) -> dict:
    s = get_settings()
    llm = build_provider(s)
    store = VectorStore("", "", "eval", s.embedding_dim)  # índice efímero, no toca producción
    await ingest_documents(load_documents(s.docs_dir, all_roles()), llm, store, s.chunk_size, s.chunk_overlap)
    pipeline = RAGPipeline(llm, store, load_prompt(s.prompts_dir, s.prompt_version), k, s.prefetch_k)

    cases = [json.loads(line) for line in EVAL_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]
    hits, rr, failures = 0, 0.0, []
    for case in cases:
        chunks, _ = await pipeline.retrieve(case["question"], case["role"], k)
        docs = list(dict.fromkeys(c.doc_id for c in chunks))
        if case["expected_doc"] in docs:
            hits += 1
            rr += 1 / (docs.index(case["expected_doc"]) + 1)
        else:
            failures.append({"question": case["question"], "expected": case["expected_doc"], "got": docs[:3]})
    await llm.aclose()
    await store.close()
    n = len(cases)
    return {"provider": s.llm_provider, "k": k, "cases": n, "hit_rate": round(hits / n, 3),
            "mrr": round(rr / n, 3), "failures": failures}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("-k", type=int, default=5)
    parser.add_argument("--min-hit-rate", type=float, default=0.0)
    args = parser.parse_args()
    report = asyncio.run(run(args.k))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["hit_rate"] < args.min_hit_rate:
        print(f"\n❌ hit_rate {report['hit_rate']} < umbral {args.min_hit_rate}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
