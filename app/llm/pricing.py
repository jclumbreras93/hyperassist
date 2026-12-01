"""Tabla de precios (USD por millón de tokens) para calcular el coste de cada petición.

Precios de la tarifa estándar de Mistral consultados en diciembre de 2026
(https://docs.mistral.ai/inference/pricing). Revísalos periódicamente: cambian.
Los modelos que no aparecen aquí (p. ej. locales con Ollama) cuentan como coste 0.
"""

from app.llm.base import Usage

# modelo -> (input, output) USD / 1M tokens
PRICES: dict[str, tuple[float, float]] = {
    # Mistral Small 4 (por defecto: mejor relación calidad/precio)
    "mistral-small-latest": (0.15, 0.60),
    "mistral-small-2603": (0.15, 0.60),
    # Ministral 3 (modelos pequeños, candidatos para el router de modelos)
    "ministral-14b-latest": (0.20, 0.20),
    "ministral-14b-2512": (0.20, 0.20),
    "ministral-8b-latest": (0.15, 0.15),
    "ministral-8b-2512": (0.15, 0.15),
    "ministral-3b-latest": (0.10, 0.10),
    "ministral-3b-2512": (0.10, 0.10),
    # Mistral Large 4 / Large 3
    "mistral-large-latest": (0.70, 2.10),
    "mistral-large-2512": (0.50, 1.50),
    # Embeddings
    "mistral-embed": (0.10, 0.0),
    "mistral-embed-2312": (0.10, 0.0),
}


def apply_cost(usage: Usage) -> Usage:
    price_in, price_out = PRICES.get(usage.model, (0.0, 0.0))
    usage.cost_usd = (usage.prompt_tokens * price_in + usage.completion_tokens * price_out) / 1_000_000
    return usage
