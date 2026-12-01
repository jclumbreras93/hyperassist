"""Lectura de documentos y extracción estructurada con el LLM."""

import io
import json
import logging

from pydantic import ValidationError
from pypdf import PdfReader

from app.documents.schemas import DocumentoExtraido
from app.llm.base import LLMProvider, Usage

log = logging.getLogger(__name__)

MAX_CHARS = 30_000  # una factura normal ocupa 2-5k caracteres; evita prompts desorbitados
MAX_BYTES = 10 * 1024 * 1024


class DocumentoIlegible(ValueError):
    pass


async def extract_text(content: bytes, filename: str, llm: LLMProvider, ocr_enabled: bool) -> tuple[str, str]:
    """Devuelve (texto, método). PDF con texto → pypdf (gratis). PDF escaneado → OCR (opcional)."""
    if len(content) > MAX_BYTES:
        raise DocumentoIlegible("El fichero supera los 10 MB.")
    name = filename.lower()
    if name.endswith((".txt", ".md")):
        return content.decode("utf-8", errors="replace"), "texto"
    if not name.endswith(".pdf"):
        raise DocumentoIlegible("Formato no soportado: sube un PDF o un .txt.")
    try:
        reader = PdfReader(io.BytesIO(content))
        # Modo "layout": conserva las columnas de las tablas (líneas de factura) separadas por espacios
        text = "\n".join(page.extract_text(extraction_mode="layout") or "" for page in reader.pages).strip()
    except Exception as exc:  # pypdf lanza excepciones variadas con PDFs corruptos
        raise DocumentoIlegible(f"No se puede leer el PDF: {exc}") from exc
    if len(text) >= 50:
        return text, "pdf_texto"
    ocr = getattr(llm, "ocr", None)
    if ocr_enabled and ocr is not None:
        return await ocr(content), "ocr"
    raise DocumentoIlegible("El PDF no contiene texto (¿escaneado?). Activa OCR_ENABLED para procesarlo con OCR.")


class Extractor:
    def __init__(self, llm: LLMProvider, prompt: dict) -> None:
        self.llm = llm
        self.prompt = prompt

    async def extract(self, text: str, filename: str) -> tuple[DocumentoExtraido, Usage]:
        user = self.prompt["user"].replace("{filename}", filename).replace("{text}", text[:MAX_CHARS])
        messages = [{"role": "system", "content": self.prompt["system"]}, {"role": "user", "content": user}]
        usage = Usage(model=getattr(self.llm, "chat_model", "unknown"))
        for attempt in (1, 2):
            result = await self.llm.chat(messages, json_mode=True, temperature=0, max_tokens=4000)
            usage.prompt_tokens += result.usage.prompt_tokens
            usage.completion_tokens += result.usage.completion_tokens
            usage.cost_usd += result.usage.cost_usd
            try:
                raw = json.loads(parse_llm_json_text(result.content))
                return DocumentoExtraido.model_validate(raw), usage
            except (json.JSONDecodeError, ValidationError) as exc:
                log.warning("Extracción no válida (intento %d): %s", attempt, exc)
                messages += [
                    {"role": "assistant", "content": result.content},
                    {"role": "user", "content": f"El JSON no cumple el formato pedido: {exc}. Devuelve solo el JSON."},
                ]
        raise DocumentoIlegible("El modelo no ha devuelto una extracción válida tras dos intentos.")


def parse_llm_json_text(raw: str) -> str:
    """Quita posibles bloques ``` alrededor del JSON."""
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else ""
        cleaned = cleaned.rsplit("```", 1)[0]
    return cleaned
