"""Cliente OpenAI-compatible frente a los distintos formatos de respuesta de los proveedores."""

import asyncio
import json

import httpx

from app.llm.openai_compat import OpenAICompatibleProvider, content_to_text


def _provider(response_message: dict) -> OpenAICompatibleProvider:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        return httpx.Response(200, json={
            "choices": [{"message": response_message}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            "model": body["model"],
        })

    p = OpenAICompatibleProvider("mistral", "k", "mistral-small-latest", "mistral-embed")
    p._client = httpx.AsyncClient(base_url="https://api.test/v1", transport=httpx.MockTransport(handler))
    return p


def test_contenido_como_lista_de_bloques_mistral_large():
    """Caso real: Mistral Large devolvía [{type: thinking}, {type: text}] y rompía la evaluación."""
    msg = {"role": "assistant", "content": [
        {"type": "thinking", "thinking": [{"type": "text", "text": "razonamiento interno"}]},
        {"type": "text", "text": '{"fiel": true, '},
        {"type": "text", "text": '"responde": 5, "motivo": "ok"}'},
    ]}
    res = asyncio.run(_provider(msg).chat([{"role": "user", "content": "x"}], model="mistral-large-latest"))
    assert json.loads(res.content) == {"fiel": True, "responde": 5, "motivo": "ok"}
    assert "razonamiento" not in res.content
    assert res.usage.model == "mistral-large-latest" and res.usage.cost_usd > 0


def test_contenido_texto_y_nulo():
    assert content_to_text("hola") == "hola"
    assert content_to_text(None) == ""
    res = asyncio.run(_provider({"role": "assistant", "content": None, "tool_calls": [
        {"id": "a1", "function": {"name": "f", "arguments": {"x": 1}}}]}).chat([{"role": "user", "content": "x"}]))
    assert res.content == "" and json.loads(res.tool_calls[0].arguments) == {"x": 1}


def test_finish_reason_length_se_registra():
    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": ""}, "finish_reason": "length"}],
                                         "usage": {"prompt_tokens": 1, "completion_tokens": 700}})

    p = OpenAICompatibleProvider("mistral", "k", "mistral-small-latest", "mistral-embed")
    p._client = httpx.AsyncClient(base_url="https://api.test/v1", transport=httpx.MockTransport(handler))
    res = asyncio.run(p.chat([{"role": "user", "content": "x"}]))
    assert res.finish_reason == "length" and res.content == ""
