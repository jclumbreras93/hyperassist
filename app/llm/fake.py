"""Proveedor determinista sin red ni coste.

Sirve para tests, CI y para probar la API sin clave. Los embeddings son una bolsa de
palabras con hashing (recuperación léxica razonable) y el "chat" responde de forma
extractiva con el primer fragmento del contexto, respetando el formato JSON pedido.
"""

import hashlib
import json
import math
import re

from app.llm.base import ChatResult, EmbeddingResult, Usage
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

    async def chat(self, messages, *, json_mode=False, temperature=None, max_tokens=None) -> ChatResult:
        prompt = messages[-1]["content"]
        sources = SOURCE_RE.findall(prompt)
        if sources:
            sid, text = sources[0]
            first = re.split(r"(?<=[.!?])\s", text.strip(), maxsplit=1)[0]
            payload = {"answer": f"{first} [{sid}]", "cited_sources": [sid], "confidence": "media"}
        else:
            payload = {"answer": "No dispongo de información suficiente.", "cited_sources": [],
                       "confidence": "baja"}
        content = json.dumps(payload, ensure_ascii=False) if json_mode else payload["answer"]
        usage = Usage(self.chat_model, len(prompt.split()), len(content.split()))
        return ChatResult(content, usage)

    async def aclose(self) -> None:
        return None
