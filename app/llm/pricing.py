"""Tabla de precios (USD por millón de tokens) para calcular el coste de cada petición.

Precios de la tarifa estándar de Mistral consultados en diciembre de 2026
(https://docs.mistral.ai/inference/pricing). Revísalos periódicamente: cambian.
Los modelos que no aparecen aquí (p. ej. locales con Ollama) cuentan como coste 0.
"""

from app.llm.base import Usage

# modelo -> (input, output) USD / 1M tokens
PRICES: dict[str, tuple[float, float]] = {
    "mistral-small-latest": (0.15, 0.60),
    "mistral-small-2603": (0.15, 0.60),
    "ministral-8b-latest": (0.15, 0.15),
    "ministral-3b-latest": (0.10, 0.10),
    "mistral-large-latest": (0.50, 1.50),
    "mistral-embed": (0.10, 0.0),
}


def apply_cost(usage: Usage) -> Usage:
    price_in, price_out = PRICES.get(usage.model, (0.0, 0.0))
    usage.cost_usd = (usage.prompt_tokens * price_in + usage.completion_tokens * price_out) / 1_000_000
    return usage
