.PHONY: install dev test lint eval up down demo

install:
	pip install -e ".[dev]"

dev:  ## API en local con Qdrant en memoria
	uvicorn app.main:app --reload

demo:  ## API sin clave ni red (proveedor fake)
	LLM_PROVIDER=fake EMBEDDING_DIM=256 uvicorn app.main:app --reload

test:
	pytest -q

lint:
	ruff check .

eval:
	python -m evals.run_retrieval_eval -k 5

up:
	docker compose up --build -d

down:
	docker compose down
