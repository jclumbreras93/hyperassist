"""Contrato común para cualquier proveedor de LLM.

La aplicación solo depende de este protocolo, así que cambiar de Mistral a OpenAI,
a un modelo local con Ollama o a un doble de test es cuestión de configuración.
"""

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class Usage:
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON tal cual lo devuelve el modelo (se valida al ejecutar la herramienta)


@dataclass
class ChatResult:
    content: str
    usage: Usage
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str | None = None  # "stop", "length" (cortado por max_tokens), "tool_calls"...

    def assistant_message(self) -> dict:
        """Mensaje del asistente para añadir al historial (incluye las llamadas a herramientas)."""
        msg: dict = {"role": "assistant", "content": self.content or ""}
        if self.tool_calls:
            msg["tool_calls"] = [
                {"id": tc.id, "type": "function", "function": {"name": tc.name, "arguments": tc.arguments}}
                for tc in self.tool_calls
            ]
        return msg


@dataclass
class EmbeddingResult:
    vectors: list[list[float]]
    usage: Usage = field(default_factory=lambda: Usage(model="unknown"))


class LLMProvider(Protocol):
    name: str

    async def chat(
        self,
        messages: list[dict],
        *,
        json_mode: bool = False,
        temperature: float | None = None,
        max_tokens: int | None = None,
        tools: list[dict] | None = None,
        model: str | None = None,
    ) -> ChatResult: ...

    async def embed(self, texts: list[str]) -> EmbeddingResult: ...

    async def aclose(self) -> None: ...


class LLMError(RuntimeError):
    """Error del proveedor tras agotar reintentos."""
