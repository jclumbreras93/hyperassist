"""Ingesta de documentos: lectura (Markdown/PDF) -> troceado -> embeddings -> Qdrant.

Cada documento declara sus metadatos en un front matter YAML:

    ---
    title: Resumen ITC-BT-25
    access: [todos]            # o una lista de roles: [administracion, direccion]
    source: REBT (RD 842/2002)
    updated: 2026-12-01      # fecha de la última revisión del documento
    ---

Para PDFs se usa un fichero hermano `documento.pdf.yaml` con los mismos campos.
"""

import logging
from dataclasses import dataclass
from pathlib import Path

import yaml
from pypdf import PdfReader

from app.llm.base import LLMProvider, Usage
from app.rag.chunking import chunk_markdown
from app.rag.store import VectorStore

log = logging.getLogger(__name__)

ALL_ROLES_ALIAS = "todos"


@dataclass
class Document:
    doc_id: str
    title: str
    roles: list[str]
    source: str
    updated: str
    text: str


def _split_front_matter(raw: str) -> tuple[dict, str]:
    if raw.startswith("---"):
        _, meta, body = raw.split("---", 2)
        return yaml.safe_load(meta) or {}, body
    return {}, raw


def _resolve_roles(access: list[str] | None, all_roles: list[str]) -> list[str]:
    access = access or []  # sin "access" = nadie lo ve (seguro por defecto)
    if ALL_ROLES_ALIAS in access:
        return list(all_roles)
    unknown = set(access) - set(all_roles)
    if unknown:
        raise ValueError(f"Roles desconocidos en front matter: {sorted(unknown)}")
    return list(access)


def load_documents(docs_dir: Path, all_roles: list[str]) -> list[Document]:
    docs: list[Document] = []
    for path in sorted(docs_dir.rglob("*")):
        if path.suffix == ".md":
            meta, body = _split_front_matter(path.read_text(encoding="utf-8"))
        elif path.suffix == ".pdf":
            sidecar = path.with_suffix(".pdf.yaml")
            meta = yaml.safe_load(sidecar.read_text(encoding="utf-8")) if sidecar.exists() else {}
            body = "\n\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
        else:
            continue
        doc_id = str(path.relative_to(docs_dir).with_suffix("")).replace("\\", "/")
        docs.append(
            Document(
                doc_id=doc_id,
                title=meta.get("title", path.stem),
                roles=_resolve_roles(meta.get("access"), all_roles),
                source=meta.get("source", ""),
                updated=str(meta.get("updated", "")),
                text=body,
            )
        )
    return docs


async def ingest_documents(
    docs: list[Document], llm: LLMProvider, store: VectorStore, chunk_size: int, overlap: int
) -> dict:
    await store.ensure_collection()
    total_chunks = 0
    usage = Usage(model="embeddings")
    for doc in docs:
        chunks = chunk_markdown(doc.text, chunk_size, overlap)
        if not chunks:
            continue
        # El título y la sección se incluyen en el texto embebido: mejora mucho la recuperación
        # de fragmentos cortos que por sí solos no dicen de qué tratan.
        contextual = [f"{doc.title} — {c.section}\n{c.text}" for c in chunks]
        emb = await llm.embed(contextual)
        usage.prompt_tokens += emb.usage.prompt_tokens
        usage.cost_usd += emb.usage.cost_usd
        await store.replace_document(
            doc.doc_id,
            [
                {
                    "dense": vec,
                    "sparse_text": ctx,
                    "payload": {
                        "doc_id": doc.doc_id,
                        "title": doc.title,
                        "section": c.section,
                        "text": c.text,
                        "source": doc.source,
                        "updated": doc.updated,
                        "roles": doc.roles,
                        "chunk_index": c.index,
                    },
                }
                for c, ctx, vec in zip(chunks, contextual, emb.vectors, strict=True)
            ],
        )
        total_chunks += len(chunks)
        log.info("Indexado %s (%d fragmentos, roles=%s)", doc.doc_id, len(chunks), doc.roles)
    return {
        "documents": len(docs),
        "chunks": total_chunks,
        "embedding_tokens": usage.prompt_tokens,
        "cost_usd": round(usage.cost_usd, 6),
    }
