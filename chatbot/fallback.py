import httpx
import logging
import re

from rag.ollama import get_ollama_base_url, select_models

logger = logging.getLogger(__name__)

_INCOMPLETE_RESPONSES = [
    "I could not understand your request. Please rephrase or provide more details.",
    "Could you please clarify your request so I can assist accurately?",
    "I don't have enough information to answer that yet. Please provide additional details or upload a related document.",
    "I'm not sure what you're looking for. Could you try rephrasing?",
]


def get_incomplete_response() -> str:
    """Return a random fallback response for incomplete/unclear queries."""
    import random
    return random.choice(_INCOMPLETE_RESPONSES)


async def get_llm_rewrite_for_gibberish(text: str) -> str | None:
    """Try to make sense of gibberish via LLM.
    Returns a cleaned version or None."""
    chat_model, _, _, _ = await select_models()
    base_url = await get_ollama_base_url()

    prompt = (
        f"The user typed the following. If it looks like gibberish or random keys, "
        f"respond with 'UNCLEAR'. If it looks like a meaningful query with typos, "
        f"correct the typos and output the corrected version only.\n\n"
        f"User input: {text}\n\n"
        f"Output:"
    )

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            url = f"{base_url}/api/generate"
            payload = {
                "model": chat_model,
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": 0.0}
            }
            r = await client.post(url, json=payload)
            if r.status_code == 200:
                result = r.json().get("response", "").strip()
                if result and result != "UNCLEAR":
                    return result
    except Exception as e:
        logger.warning(f"Gibberish rewrite failed: {e}")

    return None
