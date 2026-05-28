"""
LlamaIndex + LangChain query engine.
Pipeline: DB raw-text keyword search → LlamaIndex vector search → legacy fallback
"""
import logging
import re
import httpx
from llama_index.core import VectorStoreIndex
from llama_index.core.postprocessor import SimilarityPostprocessor
from ai.indexer import get_vector_store, get_embed_model
from app.config import settings as app_settings
from rag.ollama import select_models, ask_llm, get_ollama_base_url, _get_keywords

logger = logging.getLogger(__name__)


async def _fetch_raw_texts() -> list[dict]:
    """Fetch all raw_text + file metadata from the uploads table."""
    try:
        from db.connection import db
        rows = await db.fetch(
            "SELECT id, file_name, project_code, raw_text FROM uploads "
            "WHERE raw_text IS NOT NULL AND raw_text != '' "
            "ORDER BY created_at DESC LIMIT 30"
        )
        return [dict(r) for r in rows]
    except Exception as e:
        logger.warning(f"Could not fetch raw texts from DB: {e}")
        return []


async def _search_raw_text_by_keywords(question: str) -> str:
    """
    Keyword-search raw_text directly (no embeddings).
    Extracts a WIDER context window (~30 lines per match) so the LLM
    sees coherent paragraphs/sections rather than disconnected snippets.
    """
    keywords = _get_keywords(question)
    if not keywords:
        return ""

    docs = await _fetch_raw_texts()
    if not docs:
        return ""

    matches = []
    for doc in docs:
        raw = doc.get("raw_text", "")
        if not raw:
            continue

        lines = raw.split("\n")
        matched_indices = set()
        for i, line in enumerate(lines):
            lower = line.lower()
            for kw in keywords:
                if kw in lower:
                    start = max(0, i - 30)
                    end = min(len(lines), i + 31)
                    for j in range(start, end):
                        matched_indices.add(j)
                    break

        if not matched_indices:
            continue

        sorted_idx = sorted(matched_indices)
        # Merge contiguous blocks (gap <= 3 lines → merge)
        blocks = []
        start = sorted_idx[0]
        prev = sorted_idx[0]
        for idx in sorted_idx[1:]:
            if idx - prev > 3:
                blocks.append((start, prev + 1))
                start = idx
            prev = idx
        blocks.append((start, prev + 1))

        header = f"[Document: {doc.get('file_name', 'Unknown')}]"
        if doc.get("project_code"):
            header += f" (Project: {doc['project_code']})"
        block_texts = []
        for s, e in blocks:
            block_lines = lines[s:e]
            block_text = "\n".join(block_lines).strip()
            if block_text:
                block_texts.append(block_text)
        if block_texts:
            matches.append(f"{header}\n\n" + "\n\n...\n\n".join(block_texts))

    if not matches:
        return ""

    combined = "\n\n---\n\n".join(matches)
    if len(combined) > 10000:
        combined = combined[:10000] + "\n\n...[truncated]"
    return combined


def _node_to_text(node) -> str:
    """Convert a retrieved node into a clean text snippet with metadata."""
    meta = node.metadata or {}
    parts = [f"[Document: {meta.get('file_name', 'Unknown')}]"]
    if meta.get("project_code"):
        parts.append(f"Project: {meta['project_code']} - {meta.get('project_name', '')}")
    if meta.get("structured_json"):
        parts.append(f"Data: {meta['structured_json']}")
    parts.append(f"Content: {node.text[:2000]}")
    return "\n".join(parts)


async def retrieve_context(question: str, top_k: int = 5) -> str:
    """Retrieve relevant document chunks from LlamaIndex PGVectorStore.
    Only returns context if similarity score >= 0.4."""
    vector_store = get_vector_store()
    embed_model = get_embed_model()

    index = VectorStoreIndex.from_vector_store(
        vector_store=vector_store,
        embed_model=embed_model,
    )

    retriever = index.as_retriever(similarity_top_k=top_k)

    nodes = await retriever.aretrieve(question)

    if not nodes:
        return ""

    # Filter by similarity score — only keep good matches
    MIN_SCORE = 0.40
    scores = [(n, getattr(n, 'score', 0) or 0) for n in nodes]
    good = [n for n, s in scores if s >= MIN_SCORE]
    if not good:
        best_score = max(scores, key=lambda x: x[1])[1] if scores else 0
        logger.info(f"No relevant context found (best score was {best_score:.2f})")
        return ""

    context_parts = [_node_to_text(n) for n in good]
    return "\n\n".join(context_parts)


async def generate_ai_answer(question: str) -> str:
    """
    Full pipeline:
    1. Keyword search raw_text from DB (no embeddings — direct match)
    2. If no match, LlamaIndex PGVectorStore semantic search
    3. Fall back to legacy RAG if everything fails.
    """
    try:
        # Phase 1: DB raw-text keyword search (what the user asked for)
        context = await _search_raw_text_by_keywords(question)

        # Phase 2: If no keyword match, try LlamaIndex vector search
        if not context:
            context = await retrieve_context(question)

        if not context:
            return "I don't have that information in the database."

        answer = await ask_llm(question, context)
        return answer.strip() or "I don't have that information in the database."

    except Exception as e:
        logger.error(f"AI engine failed, falling back to RAG: {e}")
        from rag.search import generate_rag_answer
        return await generate_rag_answer(question)


async def generate_chat_response(message: str, user_name: str = "") -> str:
    """
    Pure conversational response — no RAG context, no document search.
    Uses Gemma 4 31B via /api/chat endpoint for natural day-to-day chat.
    Falls back to tinyllama if gemma4 is unavailable.
    """
    base_url = await get_ollama_base_url()

    # Check if gemma4:31b is available
    gemma_available = False
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            tags = await client.get(f"{base_url}/api/tags")
            if tags.status_code == 200:
                models = tags.json().get("models", [])
                gemma_available = any("gemma4" in m.get("name", "") for m in models)
    except Exception:
        pass

    chat_model = "gemma4:31b" if gemma_available else (await select_models())[0]

    from chatbot.prompts import CHAT_SYSTEM_PROMPT
    name_part = f" The user's name is {user_name}." if user_name else ""
    system = CHAT_SYSTEM_PROMPT + name_part

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            url = f"{base_url}/api/chat"
            payload = {
                "model": chat_model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": message}
                ],
                "stream": False,
                "options": {"temperature": 0.7}
            }
            r = await client.post(url, json=payload)
            if r.status_code == 200:
                return r.json().get("message", {}).get("content", "").strip()
    except Exception as e:
        logger.error(f"Chat response error: {e}")

    return "Hey there! How can I help?"
