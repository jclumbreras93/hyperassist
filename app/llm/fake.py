"""Proveedor determinista sin red ni coste.

Sirve para tests, CI y para probar la API sin clave. Los embeddings son una bolsa de
palabras con hashing (recuperación léxica razonable) y el "chat" responde de forma
extractiva con el primer fragmento del contexto, respetando el formato JSON pedido.
"""

import hashlib
import json
import math
import re

from app.llm.base import ChatResult, EmbeddingResult, ToolCall, Usage
from app.rag.text import tokenize

SOURCE_RE = re.compile(r'<source id="(S\d+)"[^>]*>\s*(.*?)\s*</source>', re.S)


class FakeProvider:
    name = "fake"

    def __init__(self, dim: int = 256) -> None:
        self.dim = dim
        self.chat_model = "fake-chat"
        self.embedding_model = "fake-embed"

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for tok in tokenize(text):
            h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
            vec[h % self.dim] += 1.0 if (h >> 64) & 1 else -1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    async def embed(self, texts: list[str]) -> EmbeddingResult:
        tokens = sum(len(t.split()) for t in texts)
        return EmbeddingResult([self._vector(t) for t in texts], Usage(self.embedding_model, tokens))

    async def chat(self, messages, *, json_mode=False, temperature=None, max_tokens=None, tools=None,
                   model=None) -> ChatResult:
        if tools:
            return self._agent_step(messages)
        if "EXTRACCION_DOCUMENTO" in messages[0]["content"]:
            return self._extract(messages[-1]["content"])
        prompt = messages[-1]["content"]
        sources = SOURCE_RE.findall(prompt)
        if sources:
            # Respuesta extractiva: la frase de las fuentes que más palabras comparte con la pregunta.
            question = set(tokenize(prompt.rsplit("</sources>", 1)[-1]))
            best = max(
                ((sid, sent) for sid, text in sources for sent in re.split(r"(?<=[.!?])\s+|\n+", text) if sent.strip()),
                key=lambda x: len(question & set(tokenize(x[1]))),
            )
            sid, sentence = best
            payload = {"answer": f"{sentence.strip()} [{sid}]", "cited_sources": [sid], "confidence": "media"}
        else:
            payload = {"answer": "No dispongo de información suficiente.", "cited_sources": [],
                       "confidence": "baja"}
        content = json.dumps(payload, ensure_ascii=False) if json_mode else payload["answer"]
        usage = Usage(model or self.chat_model, len(prompt.split()), len(content.split()))
        return ChatResult(content, usage)

    async def aclose(self) -> None:
        return None

    # --- Modo agente: planificador guionizado y determinista para tests/CI --------------

    def _agent_step(self, messages: list[dict]) -> ChatResult:
        request = next(m["content"] for m in messages if m["role"] == "user").lower()
        last = messages[-1]
        usage = Usage(self.chat_model, sum(len(str(m.get("content", "")).split()) for m in messages), 20)

        if last["role"] != "tool":
            sup = float(m.group(1)) if (m := re.search(r"(\d+(?:[.,]\d+)?)\s*m", request)) else 90.0
            banos = int(m.group(1)) if (m := re.search(r"(\d+)\s*baños?", request)) else 1
            args = {
                "superficie_m2": sup,
                "banos": banos,
                "aire_acondicionado": "aire" in request or "climatiz" in request,
                "calefaccion_electrica": "calefacc" in request,
                "secadora": "secadora" in request,
                "domotica": "domótic" in request or "domotic" in request,
            }
            return self._call("calcular_circuitos", args, usage)

        if last.get("name") == "calcular_circuitos":
            res = json.loads(last["content"])
            luz = sum(c.get("puntos") or 0 for c in res["circuitos"] if c["codigo"] in ("C1", "C6"))
            tomas = sum(c.get("puntos") or 0 for c in res["circuitos"] if c["codigo"] in ("C2", "C7"))
            c5 = sum(c.get("puntos") or 0 for c in res["circuitos"] if c["codigo"] in ("C5", "C12"))
            lineas = [
                {"codigo": "PL-SEN", "cantidad": luz},
                {"codigo": "TC-16", "cantidad": tomas + c5},
                {"codigo": "TC-25", "cantidad": 1},
                {"codigo": "TC-C4", "cantidad": 3},
                {"codigo": "TT-PICA", "cantidad": 1},
                {"codigo": "CIE", "cantidad": 1},
            ]
            lineas += [{"codigo": p["codigo"], "cantidad": p["cantidad"]} for p in res["partidas_cuadro"]]
            if "reforma" in request:
                sup = float(m.group(1)) if (m := re.search(r"(\d+(?:[.,]\d+)?)\s*m", request)) else 90.0
                lineas.append({"codigo": "DESM-VIV", "cantidad": sup})
            descuento = float(m.group(1)) if (m := re.search(r"descuento del? (\d+)", request)) else 0
            return self._call("calcular_presupuesto", {"lineas": lineas, "descuento_pct": descuento}, usage)

        final = {"resumen": "Presupuesto estimado generado con el proveedor de pruebas.",
                 "supuestos": ["Puntos estimados por superficie (1 luz/6 m², 1 toma/5 m²)."], "advertencias": []}
        return ChatResult(json.dumps(final, ensure_ascii=False), usage)

    def _call(self, name: str, args: dict, usage: Usage) -> ChatResult:
        self._n = getattr(self, "_n", 0) + 1
        return ChatResult("", usage, [ToolCall(id=f"call{self._n:05d}", name=name,
                                                arguments=json.dumps(args, ensure_ascii=False))])

    # --- Modo extracción: analizador del formato de los PDFs de ejemplo (data/samples) ------

    def _extract(self, text: str) -> ChatResult:
        def find(pattern: str):
            m = re.search(pattern, text, re.I | re.M)
            return m.group(1).strip() if m else None

        def num(v):
            return float(v.replace(".", "").replace(",", ".")) if v else None

        tipo = "factura" if re.search(r"FACTURA N", text) else "albaran" if re.search(r"ALBAR", text) else "otro"
        lineas = []
        for raw in text.splitlines():
            cols = [c.strip() for c in re.split(r"\t+|\s{2,}", raw.strip()) if c.strip()]
            if len(cols) < 3 or cols[0] in ("REFERENCIA",) or not re.fullmatch(r"[A-Z0-9][\w+\-]*", cols[0]):
                continue
            if not re.fullmatch(r"\d+(?:[.,]\d+)?", cols[2]):
                continue
            ln = {"referencia": cols[0], "descripcion": cols[1], "cantidad": num(cols[2])}
            if len(cols) >= 6:
                ln |= {"precio_unitario": num(cols[3]), "descuento_pct": num(cols[4]), "importe": num(cols[5])}
            lineas.append(ln)
        data = {
            "tipo": tipo,
            "numero": find(r"(?:FACTURA|ALBAR\w+) N\.?º?:\s*(\S+)"),
            "fecha": find(r"Fecha:\s*(\d{4}-\d{2}-\d{2})"),
            "proveedor_nombre": text.strip().splitlines()[0].strip() if text.strip() else None,
            "proveedor_cif": find(r"^CIF:\s*(\w+)"),
            "pedido": find(r"pedido:\s*(\S+)"),
            "albaranes": [a.strip() for a in (find(r"Albaranes:\s*(.+)") or "").split(",") if a.strip()],
            "lineas": lineas,
            "base_imponible": num(find(r"Base imponible:\s*([\d.,]+)")),
            "iva_pct": num(find(r"IVA (\d+) %")),
            "iva": num(find(r"IVA \d+ %:\s*([\d.,]+)")),
            "total": num(find(r"TOTAL FACTURA:\s*([\d.,]+)")),
        }
        usage = Usage(self.chat_model, len(text.split()), 150)
        return ChatResult(json.dumps(data, ensure_ascii=False), usage)
