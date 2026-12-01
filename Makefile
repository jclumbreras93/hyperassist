
.PHONY: install dev dev-lan test lint eval eval-answers up down demo infra observability local reset-demo

install:
	pip install -e ".[dev]"

dev:  ## API en local con Qdrant en memoria
	uvicorn app.main:app --reload

dev-lan:  ## API accesible desde otros dispositivos de la red (iPhone real): http://<IP-del-Mac>:8000
	@echo "IP del Mac: $$(ipconfig getifaddr en0 2>/dev/null || hostname -I 2>/dev/null | cut -d' ' -f1)"
	uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

demo:  ## API sin clave ni red (proveedor fake)
	LLM_PROVIDER=fake EMBEDDING_DIM=256 uvicorn app.main:app --reload

test:
	pytest -q

lint:
	ruff check .

eval:
	python -m evals.run_retrieval_eval -k 5

eval-answers:  ## Evalúa respuestas con el modelo real + LLM juez y guarda el resultado en evals/results/
	python -m evals.run_answer_eval --judge

up:
	docker compose up --build -d

down:
	docker compose down

infra:  ## Solo Qdrant + PostgreSQL en Docker (la API la arrancas con make dev)
	docker compose up -d qdrant postgres

observability:  ## Phoenix (trazas OpenTelemetry) en http://localhost:6006
	docker compose up -d phoenix

local:  ## Modelo local con Ollama (datos sin salir de la máquina)
	docker compose --profile local up -d ollama
	docker compose exec ollama ollama pull qwen3:8b
	docker compose exec ollama ollama pull nomic-embed-text

reset-demo:  ## Borra documentos, tareas, presupuestos y métricas locales (SQLite) para repetir la demo
	@if lsof -nP -iTCP:8000 -sTCP:LISTEN >/dev/null 2>&1; then \
		echo "La API está arrancada en el puerto 8000: párala primero (Ctrl+C) y vuelve a ejecutar make reset-demo."; \
		exit 1; \
	fi
	rm -f hyperassist.db
	@echo "Datos de demo borrados. Reinicia la API (make dev / make dev-lan)."
