"""Evaluación de la calidad de las RESPUESTAS del asistente (no solo de la recuperación).

Métricas por ejecución:
  - fact_recall:        proporción de hechos esperados que aparecen en la respuesta ("6 mm", "25 A"...)
  - citation_accuracy:  la respuesta cita el documento correcto
  - refusal_accuracy:   cuando el rol no tiene acceso, el asistente no responde
  - leaks:              datos confidenciales que aparecen donde no deben (DEBE ser 0)
  - faithfulness:       (opcional, --judge) un LLM juez comprueba que todo está respaldado por las fuentes

Cada ejecución se guarda en evals/results/ y se compara con la anterior del mismo proveedor y
modelo: si alguna métrica cae más de --max-drop, el proceso termina con error (detección de
regresiones al cambiar un prompt, el chunking, el modelo...).

    python -m evals.run_answer_eval                       # con el proveedor de .env (Mistral)
    python -m evals.run_answer_eval --judge               # + LLM como juez
    LLM_PROVIDER=fake python -m evals.run_answer_eval --min-citation 0.8   # como en CI
"""

import argparse
import asyncio
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from app.config import get_settings
from app.llm.factory import build_provider
from app.rag.ingest import ingest_documents, load_documents
from app.rag.pipeline import RAGPipeline, format_sources, load_prompt, parse_llm_json_raw
from app.rag.store import VectorStore
from app.rag.text import strip_accents
from app.schemas import User
from app.security import all_roles

ROOT = Path(__file__).parent
CASES = ROOT / "answer_set.jsonl"
RESULTS = ROOT / "results"
METRICS = ("fact_recall", "citation_accuracy", "refusal_accuracy", "faithfulness")
JUDGE_MAX_TOKENS = 8000


def normalize(text: str) -> str:
    """Minúsculas, sin tildes, sin markdown, decimales con punto y "25A" → "25 a"."""
    text = strip_accents(text.lower())
    text = re.sub(r"[*_`#]", "", text)
    text = re.sub(r"mm[²2]", "mm", text)  # "6 mm²" / "6 mm2" → "6 mm"
    text = re.sub(r"(\d),(\d)", r"\1.\2", text)
    return re.sub(r"(\d)(a|mm|ma|v|w)\b", r"\1 \2", text)


def contains(answer: str, item: str) -> bool:
    norm = normalize(answer)
    return any(re.search(rf"(?<![\w.]){re.escape(normalize(alt.strip()))}(?![\w])", norm) for alt in item.split("|"))


async def judge(llm, prompt: dict, question: str, answer: str, sources: str, model: str | None) -> dict:
    user = (prompt["user"].replace("{question}", question).replace("{answer}", answer)
            .replace("{sources}", sources))
    res = await llm.chat([{"role": "system", "content": prompt["system"]}, {"role": "user", "content": user}],
                         json_mode=True, temperature=0, model=model,
                         max_tokens=JUDGE_MAX_TOKENS)  # los modelos que razonan gastan tokens antes del JSON
    cost = res.usage.cost_usd
    raw = parse_llm_json_raw(res.content)
    candidates = [raw] + re.findall(r"\{.*\}", raw, re.S)  # JSON con texto alrededor
    for candidate in candidates:
        try:
            verdict = json.loads(candidate)
            if isinstance(verdict, dict) and "fiel" in verdict:
                if isinstance(verdict["fiel"], str):
                    verdict["fiel"] = verdict["fiel"].strip().lower() in ("true", "si", "sí")
                return verdict | {"cost_usd": cost}
        except json.JSONDecodeError:
            continue
    return {"fiel": None, "responde": None, "motivo": "respuesta del juez no válida",
            "finish_reason": res.finish_reason, "raw": res.content[:500], "cost_usd": cost}


async def run(use_judge: bool) -> dict:
    s = get_settings()
    llm = build_provider(s)
    store = VectorStore("", "", "eval_answers", s.embedding_dim)
    await ingest_documents(load_documents(s.docs_dir, all_roles()), llm, store, s.chunk_size, s.chunk_overlap)
    prompt = load_prompt(s.prompts_dir, s.prompt_version)
    pipeline = RAGPipeline(llm, store, prompt, s.top_k, s.prefetch_k, cache=None, small_model=s.small_model or None)
    judge_prompt = load_prompt(s.prompts_dir, "eval_juez_v2") if use_judge else None

    cases = [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines() if line.strip()]
    detail: list[dict] = []
    facts_hit = facts_total = cit_ok = cit_n = ref_ok = ref_n = leaks = faithful = judged = judge_errors = 0
    cost = judge_cost = 0.0
    for case in cases:
        resp = await pipeline.ask(case["question"], User(name="eval", role=case["role"]))
        cost += resp.meta.cost_usd
        cited = {c.doc_id for c in resp.citations}
        row = {"id": case["id"], "role": case["role"], "answer": resp.answer, "cited": sorted(cited),
               "route": resp.meta.route, "model": resp.meta.model}
        if case.get("expect_no_answer"):
            ref_n += 1
            leaked = [x for x in case.get("must_not_include", []) if contains(resp.answer, x)]
            leaked += [d for d in case.get("forbidden_docs", []) if d in cited]
            leaks += len(leaked)
            ok = not leaked and not (cited & set(case.get("forbidden_docs", [])))
            ref_ok += ok
            row |= {"refusal_ok": ok, "leaked": leaked}
        else:
            hits = [x for x in case["must_include"] if contains(resp.answer, x)]
            facts_hit += len(hits)
            facts_total += len(case["must_include"])
            cit_n += 1
            cit_ok += case["expected_doc"] in cited
            row |= {"facts": f"{len(hits)}/{len(case['must_include'])}",
                    "missing": [x for x in case["must_include"] if x not in hits],
                    "citation_ok": case["expected_doc"] in cited}
            if judge_prompt and resp.citations:
                srcs, _ = await pipeline.retrieve(case["question"], case["role"])
                verdict = await judge(llm, judge_prompt, case["question"], resp.answer, format_sources(srcs),
                                      s.judge_model or None)
                judge_cost += verdict.pop("cost_usd", 0.0)
                row["judge"] = verdict
                if verdict.get("fiel") is not None:
                    judged += 1
                    faithful += bool(verdict["fiel"])
                else:
                    judge_errors += 1
        detail.append(row)
    await llm.aclose()
    await store.close()
    return {
        "fecha": datetime.now(UTC).isoformat(timespec="seconds"),
        "provider": s.llm_provider,
        "model": s.chat_model,
        "small_model": s.small_model or None,
        "judge_model": (s.judge_model or s.chat_model) if use_judge else None,
        "judge_prompt": judge_prompt["version"] if judge_prompt else None,
        "prompt_version": prompt["version"],
        "cases": len(cases),
        "metrics": {
            "fact_recall": round(facts_hit / facts_total, 3) if facts_total else None,
            "citation_accuracy": round(cit_ok / cit_n, 3) if cit_n else None,
            "refusal_accuracy": round(ref_ok / ref_n, 3) if ref_n else None,
            "faithfulness": round(faithful / judged, 3) if judged else None,
            "leaks": leaks,
            "judge_errors": judge_errors,
        },
        "cost_usd": round(cost, 6),
        "judge_cost_usd": round(judge_cost, 6),
        "total_cost_usd": round(cost + judge_cost, 6),
        "detail": detail,
    }


def previous(report: dict) -> dict | None:
    if not RESULTS.exists():
        return None
    same = sorted(p for p in RESULTS.glob("*.json")
                  if (r := json.loads(p.read_text())).get("provider") == report["provider"]
                  and r.get("model") == report["model"])
    return json.loads(same[-1].read_text()) if same else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--judge", action="store_true", help="Usar un LLM como juez de fidelidad")
    ap.add_argument("--min-citation", type=float, default=0.0)
    ap.add_argument("--min-facts", type=float, default=0.0)
    ap.add_argument("--max-drop", type=float, default=0.05,
                    help="Caída máxima permitida frente a la ejecución anterior")
    ap.add_argument("--no-save", action="store_true")
    args = ap.parse_args()

    report = asyncio.run(run(args.judge))
    prev = previous(report)
    problems = []
    m = report["metrics"]
    if m["leaks"]:
        problems.append(f"{m['leaks']} fuga(s) de información confidencial")
    if m["judge_errors"]:
        problems.append(f"{m['judge_errors']} respuesta(s) del juez no válidas: revisa 'raw' en el detalle")
    if (m["citation_accuracy"] or 0) < args.min_citation:
        problems.append(f"citation_accuracy {m['citation_accuracy']} < {args.min_citation}")
    if (m["fact_recall"] or 0) < args.min_facts:
        problems.append(f"fact_recall {m['fact_recall']} < {args.min_facts}")
    comparison = {}
    if prev:
        for k in METRICS:
            old, new = prev["metrics"].get(k), m.get(k)
            if old is not None and new is not None:
                comparison[k] = {"antes": old, "ahora": new, "delta": round(new - old, 3)}
                if new < old - args.max_drop:
                    problems.append(f"regresión en {k}: {old} → {new}")
    report["comparacion_con_anterior"] = comparison or None

    print(json.dumps({k: v for k, v in report.items() if k != "detail"}, ensure_ascii=False, indent=2))
    for row in report["detail"]:
        flag = "✅" if row.get("citation_ok", row.get("refusal_ok")) and not row.get("missing") else "⚠️"
        print(f"{flag} {row['id']:<22} {row.get('facts', 'rechazo'):<8} {row['answer'][:90]!r}")
    if not args.no_save:
        RESULTS.mkdir(exist_ok=True)
        name = f"{report['fecha'].replace(':', '')}_{report['provider']}_{report['prompt_version']}.json"
        (RESULTS / name).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if problems:
        print("\n❌ " + "\n❌ ".join(problems), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
