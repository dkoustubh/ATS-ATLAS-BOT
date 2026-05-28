"""
LlamaIndex-based document indexer.
Ingests documents → chunks → embeds (Ollama) → stores in PGVectorStore.
"""
import logging
from sqlalchemy import make_url
from llama_index.core import Document, Settings
from llama_index.core.node_parser import SentenceSplitter
from llama_index.vector_stores.postgres import PGVectorStore
from llama_index.embeddings.ollama import OllamaEmbedding
from app.config import settings as app_settings

logger = logging.getLogger(__name__)

_embed_model = None
_vector_store = None
_async_conn_str = None
_sync_conn_str = None


def _get_conn_strings() -> tuple[str, str]:
    global _sync_conn_str, _async_conn_str
    if _sync_conn_str:
        return _sync_conn_str, _async_conn_str
    raw = app_settings.database_url
    _sync_conn_str = raw
    _async_conn_str = raw.replace("postgresql://", "postgresql+asyncpg://", 1)
    return _sync_conn_str, _async_conn_str


def _init_settings():
    """Initialise LlamaIndex global settings with Ollama embedding.
    Probes LAN then WAN URLs to find a reachable Ollama instance."""
    global _embed_model
    if _embed_model is not None:
        return

    import httpx
    base_url = app_settings.ollama_lan_url
    for candidate in [app_settings.ollama_lan_url, app_settings.ollama_wan_url]:
        try:
            r = httpx.get(f"{candidate}/api/tags", timeout=2.0)
            if r.status_code == 200:
                base_url = candidate
                break
        except Exception:
            continue

    _embed_model = OllamaEmbedding(
        model_name="nomic-embed-text",
        base_url=base_url,
        ollama_additional_kwargs={"mirostat": 0},
    )
    Settings.embed_model = _embed_model


def get_embed_model() -> OllamaEmbedding:
    _init_settings()
    return _embed_model


def get_vector_store(table_name: str = "llama_docs") -> PGVectorStore:
    global _vector_store
    if _vector_store is None:
        _init_settings()
        sync_cs, async_cs = _get_conn_strings()
        _vector_store = PGVectorStore(
            connection_string=sync_cs,
            async_connection_string=async_cs,
            table_name=table_name,
            schema_name="public",
            embed_dim=768,
            hybrid_search=True,
            text_search_config="english",
            use_jsonb=True,
        )
    return _vector_store


async def index_document(
    file_bytes: bytes,
    filename: str,
    project_code: str,
    project_name: str,
    department: str = "",
    employee: str = "",
    file_type: str = "",
    structured_json: dict = None,
    raw_text: str = "",
    comments: str = "",
    upload_id: int = None,
) -> bool:
    """Index a document using LlamaIndex → PGVectorStore."""
    from rag.parser import parse_document

    vector_store = get_vector_store()

    if not raw_text:
        result = await parse_document(file_bytes, filename)
        raw_text = result.get("raw_text", "")

    if not raw_text.strip():
        raw_text = comments or f"[{filename} - no extractable text]"

    metadata = {
        "file_name": filename,
        "project_code": project_code,
        "project_name": project_name,
        "department": department,
        "employee": employee,
        "file_type": file_type,
        "comments": comments,
        "upload_id": str(upload_id) if upload_id else "",
    }
    # Build enhanced text with structured data prepended
    enhanced_text = raw_text
    if structured_json:
        import json as _json
        j = structured_json
        header_parts = [f"Document Type: {j.get('document_type', 'Unknown')}"]
        if j.get("amounts", {}).get("total_value"):
            amt = j["amounts"]
            header_parts.append(f"Total Value: {amt['total_value']} {amt.get('currency', '')}".strip())
        items = j.get("items", [])
        if items:
            for it in items[:5]:
                name = it.get("name", "")
                qty = it.get("qty", "")
                price = it.get("unit_price", "")
                if qty or price:
                    header_parts.append(f"Item: {name} x {qty} @ {price}")
        ents = j.get("key_entities", {})
        if ents.get("vendors"): header_parts.append(f"Vendors: {', '.join(ents['vendors'][:3])}")
        if ents.get("materials"): header_parts.append(f"Materials: {', '.join(ents['materials'][:3])}")
        if ents.get("part_numbers"): header_parts.append(f"Part #: {', '.join(ents['part_numbers'][:3])}")
        structured_text = " | ".join(header_parts)
        metadata["structured_json"] = structured_text[:400]
        enhanced_text = f"[STRUCTURED DATA]\n{structured_text}\n\n[RAW TEXT]\n{raw_text}"

    doc = Document(text=enhanced_text, metadata=metadata)

    try:
        from llama_index.core import VectorStoreIndex, StorageContext

        storage_context = StorageContext.from_defaults(vector_store=vector_store)
        _ = VectorStoreIndex.from_documents(
            [doc],
            storage_context=storage_context,
            embed_model=get_embed_model(),
            show_progress=False,
        )
        logger.info(f"Indexed {filename} via LlamaIndex")
        return True
    except Exception as e:
        logger.error(f"LlamaIndex indexing failed for {filename}: {e}")
        return False
