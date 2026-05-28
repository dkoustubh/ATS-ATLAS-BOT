import httpx
import logging

from chatbot.prompts import REWRITER_SYSTEM_PROMPT
from rag.ollama import get_ollama_base_url, select_models

logger = logging.getLogger(__name__)


def _is_shorthand(text: str) -> bool:
    """Detect if text looks like shorthand (short, few words, no full structure)."""
    words = text.strip().split()
    if len(words) <= 3:
        return True
    if "," in text and len(text) < 40:
        return True
    return False


async def rewrite_query(text: str) -> str:
    """Expand shorthand/incomplete queries into clear questions.
    Returns the rewritten query, or original text if it already looks complete."""
    if not _is_shorthand(text):
        return text

    chat_model, _, _, _ = await select_models()
    base_url = await get_ollama_base_url()

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            url = f"{base_url}/api/generate"
            payload = {
                "model": chat_model,
                "prompt": f"{REWRITER_SYSTEM_PROMPT}\n\nInput: {text}\nOutput:",
                "stream": False,
                "options": {"temperature": 0.1}
            }
            r = await client.post(url, json=payload)
            if r.status_code == 200:
                result = r.json().get("response", "").strip()
                if result and len(result) > len(text):
                    return result
    except Exception as e:
        logger.warning(f"Query rewrite failed: {e}")

    return text
