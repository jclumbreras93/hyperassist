from app.config import Settings
from app.llm.base import LLMProvider
from app.llm.fake import FakeProvider
from app.llm.openai_compat import DEFAULT_BASE_URLS, OpenAICompatibleProvider, data_location


def build_provider(settings: Settings) -> LLMProvider:
    name = settings.llm_provider.lower()
    if name == "fake":
        return FakeProvider(dim=settings.embedding_dim)
    if name not in DEFAULT_BASE_URLS:
        raise ValueError(f"Proveedor no soportado: {name}. Usa mistral, openai, ollama o fake.")
    if name != "ollama" and not settings.llm_api_key:
        raise ValueError(f"Falta LLM_API_KEY para el proveedor {name} (o usa LLM_PROVIDER=fake).")
    return OpenAICompatibleProvider(
        name=name,
        api_key=settings.llm_api_key,
        chat_model=settings.chat_model,
        embedding_model=settings.embedding_model,
        base_url=settings.llm_base_url,
        timeout_s=settings.llm_timeout_s,
        temperature=settings.llm_temperature,
        max_tokens=settings.max_output_tokens,
    )


def provider_location(settings: Settings) -> str:
    name = settings.llm_provider.lower()
    return data_location(name, settings.llm_base_url or DEFAULT_BASE_URLS.get(name, ""))
