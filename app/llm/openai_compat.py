"""Cliente para APIs con formato OpenAI (`/chat/completions`, `/embeddings`).

Mistral, OpenAI y Ollama exponen este mismo formato, así que un único cliente
ligero con httpx cubre los tres sin depender de SDKs distintos.
"""

import asyncio
import base64
import json
import logging
import re

import httpx

from app.llm.base import ChatResult, EmbeddingResult, LLMError, ToolCall, Usage
from app.llm.pricing import apply_cost

log = logging.getLogger(__name__)

DEFAULT_BASE_URLS = {
    "mistral": "https://api.mistral.ai/v1",
    "openai": "https://api.openai.com/v1",
    "ollama": "http://localhost:11434/v1",
}

RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}


def data_location(provider: str, base_url: str) -> str:
    """Dónde se procesan los datos enviados al modelo (registro de actividades / auditoría)."""
    if provider in ("ollama", "fake") or re.search(r"localhost|127\.0\.0\.1|host\.docker\.internal", base_url):
        return "local (los datos no salen de la máquina)"
    if "api.eu.mistral.ai" in base_url:
        return "UE/AELC (Mistral, endpoint regional europeo)"
    if "api.us.mistral.ai" in base_url:
        return "EE. UU. (Mistral, endpoint regional de EE. UU.)"
    if "api.mistral.ai" in base_url:
        return "Mistral, endpoint global (sin ubicación garantizada)"
    if "openai.com" in base_url:
        return "OpenAI (fuera de la UE)"
    return f"desconocida ({base_url})"


def content_to_text(content) -> str:
    """Normaliza el contenido de la respuesta a texto.

    Algunos modelos (p. ej. Mistral Large 4 o los de razonamiento) devuelven una LISTA de bloques
    en lugar de una cadena: [{"type": "thinking", ...}, {"type": "text", "text": "..."}].
    Se conserva solo el texto final; el razonamiento interno se descarta.
    """
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type", "text") == "text":
                parts.append(block.get("text", ""))
        return "".join(parts)
    return str(content)


class OpenAICompatibleProvider:
    def __init__(
        self,
        name: str,
        api_key: str,
        chat_model: str,
        embedding_model: str,
        base_url: str = "",
        timeout_s: float = 60.0,
        temperature: float = 0.1,
        max_tokens: int = 700,
        max_retries: int = 3,
    ) -> None:
        self.name = name
        self.chat_model = chat_model
        self.embedding_model = embedding_model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.max_retries = max_retries
        self.base_url = base_url or DEFAULT_BASE_URLS[name]
        # Endpoints regionales de Mistral (api.eu / api.us): 1,1× el precio de lista
        self.price_multiplier = 1.1 if re.search(r"api\.(eu|us)\.mistral\.ai", self.base_url) else 1.0
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.AsyncClient(
            base_url=self.base_url, headers=headers, timeout=timeout_s
        )

    async def _post(self, path: str, payload: dict) -> dict:
        """POST con reintentos y backoff exponencial ante rate limits y errores transitorios."""
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = await self._client.post(path, json=payload)
                if resp.status_code in RETRYABLE_STATUS and attempt < self.max_retries:
                    raise httpx.HTTPStatusError("retryable", request=resp.request, response=resp)
                resp.raise_for_status()
                return resp.json()
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                if status is not None and status not in RETRYABLE_STATUS:
                    raise LLMError(f"{self.name} {path} -> HTTP {status}: {exc.response.text[:300]}") from exc
                if attempt == self.max_retries:
                    raise LLMError(f"{self.name} {path} falló tras {attempt} intentos: {exc}") from exc
                wait = 2 ** (attempt - 1)
                log.warning("Reintentando %s %s en %ss (intento %s): %s", self.name, path, wait, attempt, exc)
                await asyncio.sleep(wait)
        raise LLMError("inalcanzable")

    async def chat(
        self,
        messages: list[dict],
        *,
        json_mode: bool = False,
        temperature: float | None = None,
        max_tokens: int | None = None,
        tools: list[dict] | None = None,
        model: str | None = None,
    ) -> ChatResult:
        model = model or self.chat_model
        payload: dict = {
            "model": model,
            "messages": messages,
            "temperature": self.temperature if temperature is None else temperature,
            "max_tokens": max_tokens or self.max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        data = await self._post("/chat/completions", payload)
        usage_raw = data.get("usage") or {}
        usage = apply_cost(
            Usage(
                model=model,
                prompt_tokens=usage_raw.get("prompt_tokens", 0),
                completion_tokens=usage_raw.get("completion_tokens", 0),
            )
        )
        choice = data["choices"][0]
        message = choice["message"]
        tool_calls = [
            ToolCall(
                id=tc["id"],
                name=tc["function"]["name"],
                arguments=tc["function"]["arguments"]
                if isinstance(tc["function"]["arguments"], str)
                else json.dumps(tc["function"]["arguments"], ensure_ascii=False),
            )
            for tc in message.get("tool_calls") or []
        ]
        if choice.get("finish_reason") == "length":
            log.warning("Respuesta de %s cortada por max_tokens (%s)", model, payload["max_tokens"])
        usage.cost_usd *= self.price_multiplier
        return ChatResult(content=content_to_text(message.get("content")), usage=usage, tool_calls=tool_calls,
                          finish_reason=choice.get("finish_reason"))

    async def embed(self, texts: list[str]) -> EmbeddingResult:
        vectors: list[list[float]] = []
        total_tokens = 0
        for i in range(0, len(texts), 32):  # lotes para no superar límites del proveedor
            data = await self._post("/embeddings", {"model": self.embedding_model, "input": texts[i : i + 32]})
            vectors.extend(item["embedding"] for item in sorted(data["data"], key=lambda d: d["index"]))
            total_tokens += (data.get("usage") or {}).get("prompt_tokens", 0)
        usage = apply_cost(Usage(model=self.embedding_model, prompt_tokens=total_tokens))
        usage.cost_usd *= self.price_multiplier
        return EmbeddingResult(vectors=vectors, usage=usage)

    async def ocr(self, pdf: bytes, model: str = "mistral-ocr-latest") -> str:
        """OCR de PDFs escaneados con Mistral OCR (4 $ / 1.000 páginas). Solo disponible con Mistral."""
        if self.name != "mistral":
            raise LLMError("El OCR solo está implementado para el proveedor Mistral.")
        data_url = "data:application/pdf;base64," + base64.b64encode(pdf).decode()
        document = {"type": "document_url", "document_url": data_url}
        data = await self._post("/ocr", {"model": model, "document": document})
        return "\n\n".join(page.get("markdown", "") for page in data.get("pages", []))

    async def aclose(self) -> None:
        await self._client.aclose()
