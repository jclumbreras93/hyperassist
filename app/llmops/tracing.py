"""Trazas con OpenTelemetry (convenciones semánticas GenAI).

Neutral respecto al proveedor: las mismas trazas van a Langfuse, Phoenix, Grafana Tempo,
Datadog... Solo hay que configurar las variables estándar de OpenTelemetry:

    OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://localhost:6006/v1/traces        # Phoenix local
    OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=https://cloud.langfuse.com/api/public/otel/v1/traces
    OTEL_EXPORTER_OTLP_TRACES_HEADERS=Authorization=Basic <base64(pk:sk)>    # Langfuse

Sin esas variables el tracer es un no-op: coste cero en tests y en local.
"""

import logging
import os

from opentelemetry import trace

from app.llm.base import ChatResult, EmbeddingResult, LLMProvider

log = logging.getLogger(__name__)
tracer = trace.get_tracer("hyperassist")
_configured = False


def setup_tracing(service_name: str = "hyperassist") -> bool:
    """Activa la exportación OTLP si hay un endpoint configurado. Devuelve si quedó activa."""
    global _configured
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT") or os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    if _configured or not endpoint:
        return _configured
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    _configured = True
    log.info("Trazas OpenTelemetry activas → %s", endpoint)
    return True


class TracedProvider:
    """Envuelve un LLMProvider y crea un span por llamada con modelo, tokens y coste."""

    def __init__(self, inner: LLMProvider) -> None:
        self.inner = inner
        self.name = inner.name

    def __getattr__(self, item):  # chat_model, embedding_model, ocr...
        return getattr(self.inner, item)

    async def chat(self, messages, **kwargs) -> ChatResult:
        model = kwargs.get("model") or getattr(self.inner, "chat_model", "unknown")
        with tracer.start_as_current_span(f"chat {model}") as span:
            span.set_attribute("gen_ai.operation.name", "chat")
            span.set_attribute("gen_ai.system", self.inner.name)
            span.set_attribute("gen_ai.request.model", model)
            if kwargs.get("tools"):
                span.set_attribute("gen_ai.request.tools", len(kwargs["tools"]))
            result = await self.inner.chat(messages, **kwargs)
            span.set_attribute("gen_ai.usage.input_tokens", result.usage.prompt_tokens)
            span.set_attribute("gen_ai.usage.output_tokens", result.usage.completion_tokens)
            span.set_attribute("hyperassist.cost_usd", result.usage.cost_usd)
            if result.tool_calls:
                span.set_attribute("gen_ai.response.tool_calls", ",".join(tc.name for tc in result.tool_calls))
            return result

    async def embed(self, texts: list[str]) -> EmbeddingResult:
        with tracer.start_as_current_span(f"embeddings {getattr(self.inner, 'embedding_model', '')}") as span:
            span.set_attribute("gen_ai.operation.name", "embeddings")
            span.set_attribute("gen_ai.system", self.inner.name)
            span.set_attribute("hyperassist.texts", len(texts))
            result = await self.inner.embed(texts)
            span.set_attribute("gen_ai.usage.input_tokens", result.usage.prompt_tokens)
            return result

    async def aclose(self) -> None:
        await self.inner.aclose()
