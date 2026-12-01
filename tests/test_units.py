import pytest

from app.llm.base import Usage
from app.llm.pricing import apply_cost
from app.rag.chunking import chunk_markdown
from app.rag.ingest import _resolve_roles
from app.rag.pipeline import parse_llm_json
from app.rag.text import tokenize

ROLES = ["tecnico", "jefe_obra", "administracion", "direccion"]


def test_tokenize_normalizes_accents_numbers_and_stopwords():
    assert tokenize("La sección de 2,5 mm² del Circuito") == ["seccion", "2.5", "mm", "circuito"]


def test_chunking_keeps_heading_path():
    md = "# A\nintro\n## B\ntexto b\n### C\ntexto c"
    chunks = chunk_markdown(md)
    assert [c.section for c in chunks] == ["A", "A > B", "A > B > C"]


def test_chunking_splits_long_sections():
    md = "# T\n" + " ".join(f"Frase número {i}." for i in range(300))
    chunks = chunk_markdown(md, size=300, overlap=50)
    assert len(chunks) > 5
    assert all(len(c.text) <= 360 for c in chunks)


def test_roles_alias_and_validation():
    assert _resolve_roles(["todos"], ROLES) == ROLES
    assert _resolve_roles(None, ROLES) == []  # seguro por defecto
    with pytest.raises(ValueError):
        _resolve_roles(["becario"], ROLES)


def test_parse_llm_json_accepts_code_fences():
    ans = parse_llm_json('```json\n{"answer": "x [S1]", "cited_sources": ["S1"], "confidence": "alta"}\n```')
    assert ans.cited_sources == ["S1"]


def test_cost_calculation():
    u = apply_cost(Usage("mistral-small-latest", prompt_tokens=1_000_000, completion_tokens=1_000_000))
    assert u.cost_usd == pytest.approx(0.75)
    assert apply_cost(Usage("modelo-local", 1000, 1000)).cost_usd == 0


def test_comprobacion_de_hechos_de_la_evaluacion():
    from evals.run_answer_eval import contains

    texto = "Sección mínima de **6 mm²** y un **interruptor automático de 25 A**; aislamiento 0,5 MΩ."
    assert contains(texto, "6 mm") and contains(texto, "25 a|25 amperios")
    assert contains(texto, "0.5") and contains(texto, "mω")
    assert contains("PIA de 25A con cable de 6mm2", "25 a") and contains("cable de 6mm2", "6 mm")
    assert not contains("250 A y 16 mm²", "25 a") and not contains("16 mm²", "6 mm")



def test_juez_con_texto_alrededor_del_json():
    import asyncio

    from app.llm.base import ChatResult, Usage
    from evals.run_answer_eval import judge

    class Judge:
        def __init__(self, content):
            self.content = content

        async def chat(self, *_, **__):
            return ChatResult(self.content, Usage("j"))

    prompt = {"system": "s", "user": "{question}{answer}{sources}"}
    texto = 'Tras revisar las fuentes: {"fiel": "true", "responde": 4, "motivo": "ok"} Fin.'
    assert asyncio.run(judge(Judge(texto), prompt, "q", "a", "s", None))["fiel"] is True
    malo = asyncio.run(judge(Judge("no sé"), prompt, "q", "a", "s", None))
    assert malo["fiel"] is None and malo["raw"] == "no sé"
