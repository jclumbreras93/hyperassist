"""Logs estructurados en JSON y métricas agregadas en memoria (coste, tokens, latencia).

Es deliberadamente simple: en la fase de LLMOps se conecta Langfuse/OpenTelemetry,
pero ya desde el primer día cada respuesta sabe cuánto ha costado y cuánto ha tardado.
"""

import json
import logging
import statistics
import threading
from collections import deque

from app.schemas import Meta


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {"level": record.levelname, "logger": record.name, "msg": record.getMessage()}
        payload.update(getattr(record, "extra_fields", {}))
        return json.dumps(payload, ensure_ascii=False)


def setup_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=level, handlers=[handler], force=True)


class Metrics:
    def __init__(self, window: int = 1000) -> None:
        self._lock = threading.Lock()
        self.requests = 0
        self.no_context = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.cost_usd = 0.0
        self.latencies: deque[int] = deque(maxlen=window)

    def record(self, meta: Meta) -> None:
        with self._lock:
            self.requests += 1
            self.no_context += meta.chunks_retrieved == 0
            self.prompt_tokens += meta.prompt_tokens
            self.completion_tokens += meta.completion_tokens
            self.cost_usd += meta.cost_usd
            self.latencies.append(meta.latency_ms)

    def snapshot(self) -> dict:
        with self._lock:
            lat = sorted(self.latencies)

            def pct(p: float) -> int | None:
                return lat[min(len(lat) - 1, int(p * len(lat)))] if lat else None

            return {
                "requests": self.requests,
                "requests_without_context": self.no_context,
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "cost_usd_total": round(self.cost_usd, 6),
                "cost_usd_avg": round(self.cost_usd / self.requests, 8) if self.requests else 0,
                "latency_ms": {
                    "p50": pct(0.5),
                    "p95": pct(0.95),
                    "mean": round(statistics.fmean(lat)) if lat else None,
                },
            }
