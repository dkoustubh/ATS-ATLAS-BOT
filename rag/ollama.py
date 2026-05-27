import httpx
import base64
import logging
from app.config import settings

logger = logging.getLogger(__name__)

# Fallback defaults
DEFAULT_CHAT_MODEL = "mistral:7b"
DEFAULT_EMBEDDING_MODEL = "nomic-embed-text:latest"

_cached_ollama_url = None
_selected_chat_model = None
_selected_embed_model = None
_selected_vision_model = None

async def get_ollama_base_url() -> str:
    """
    Probes the LAN and WAN URLs to find which Ollama instance is reachable.
    Caches the result and only re-probes if the connection fails.
    """
    global _cached_ollama_url, _selected_chat_model, _selected_embed_model, _selected_vision_model
    
    if _cached_ollama_url:
        try:
            async with httpx.AsyncClient(timeout=1.5) as client:
                r = await client.get(f"{_cached_ollama_url}/api/tags")
                if r.status_code == 200:
                    return _cached_ollama_url
        except Exception:
            logger.warning(f"Cached Ollama URL {_cached_ollama_url} failed. Re-probing...")
            
    # Probing LAN and WAN
    urls = [
        settings.ollama_lan_url,
        settings.ollama_wan_url
    ]
    
    async with httpx.AsyncClient(timeout=2.0) as client:
        for url in urls:
            try:
                r = await client.get(f"{url}/api/tags")
                if r.status_code == 200:
                    logger.info(f"Reachable Ollama API found at: {url}")
                    if _cached_ollama_url != url:
                        # Reset selected models cache if the endpoint has switched
                        _selected_chat_model = None
                        _selected_embed_model = None
                        _selected_vision_model = None
                    _cached_ollama_url = url
                    return url
            except Exception as e:
                logger.warning(f"Ollama endpoint {url} unreachable: {e}")
                
    # Default fallback to LAN
    return settings.ollama_lan_url

async def get_available_models():
    """
    Queries Ollama to get lists of available chat and vision models.
    """
    try:
        base_url = await get_ollama_base_url()
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(f"{base_url}/api/tags")
            if r.status_code == 200:
                data = r.json()
                models = [m["name"] for m in data.get("models", [])]
                return models
    except Exception as e:
        logger.error(f"Error querying Ollama tags: {e}")
    return []

async def select_models():
    """
    Selects the best available chat, embedding, and vision models.
    Caches results to avoid hitting the tags endpoint on every call.
    """
    global _selected_chat_model, _selected_embed_model, _selected_vision_model
    
    if _selected_chat_model and _selected_embed_model:
        return _selected_chat_model, _selected_embed_model, _selected_vision_model
        
    models = await get_available_models()
    
    chat_model = DEFAULT_CHAT_MODEL
    embed_model = DEFAULT_EMBEDDING_MODEL
    vision_model = None

    # Check for embedding model
    if models:
        nomic_models = [m for m in models if "nomic-embed-text" in m]
        if nomic_models:
            embed_model = nomic_models[0]
        else:
            embed_candidates = [m for m in models if "embed" in m]
            if embed_candidates:
                embed_model = embed_candidates[0]

        # Check for chat model
        chat_candidates = [m for m in models if "mistral" in m or "llama" in m or "qwen" in m or "gemma" in m or "phi" in m]
        chat_candidates = [m for m in chat_candidates if "embed" not in m and "vision" not in m and "vl" not in m]
        
        def get_model_size_rank(model_name: str) -> int:
            name_lower = model_name.lower()
            if "tiny" in name_lower or "1b" in name_lower or "137m" in name_lower:
                return 1
            if "3b" in name_lower or "4b" in name_lower:
                return 2
            if "7b" in name_lower or "8b" in name_lower:
                return 3
            if "14b" in name_lower or "15b" in name_lower:
                return 4
            if "22b" in name_lower or "24b" in name_lower:
                return 5
            if "30b" in name_lower or "31b" in name_lower or "32b" in name_lower or "35b" in name_lower:
                return 6
            if "70b" in name_lower or "8x7b" in name_lower:
                return 7
            return 8

        if chat_candidates:
            chat_candidates.sort(key=get_model_size_rank)
            chat_model = chat_candidates[0]
        else:
            non_embed = [m for m in models if "embed" not in m]
            if non_embed:
                non_embed.sort(key=get_model_size_rank)
                chat_model = non_embed[0]
            else:
                chat_model = models[0]

        # Check for vision model
        vision_candidates = [m for m in models if "vision" in m or "vl" in m or "llava" in m or "minicpm" in m]
        if vision_candidates:
            vision_model = vision_candidates[0]
            
    _selected_chat_model = chat_model
    _selected_embed_model = embed_model
    _selected_vision_model = vision_model
    
    return chat_model, embed_model, vision_model

async def get_embedding(text: str) -> list[float]:
    """
    Generates text embeddings using nomic-embed-text (768 dimensions).
    """
    chat_model, embed_model, _ = await select_models()
    base_url = await get_ollama_base_url()
    
    trimmed_text = text[:8000]
    
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            url = f"{base_url}/api/embeddings"
            payload = {
                "model": embed_model,
                "prompt": trimmed_text
            }
            r = await client.post(url, json=payload)
            if r.status_code == 200:
                return r.json().get("embedding", [])
            else:
                logger.error(f"Ollama embedding error: {r.status_code} - {r.text}")
    except Exception as e:
        logger.error(f"Exception generating embedding: {e}")
    
    return [0.0] * 768

async def generate_summary(text: str, file_name: str, file_type: str) -> str:
    """
    Generates a concise corporate summary of document text.
    """
    chat_model, _, _ = await select_models()
    base_url = await get_ollama_base_url()
    
    prompt = (
        f"You are an AI assistant summarizing work documents for management.\n"
        f"File Name: {file_name}\n"
        f"File Type: {file_type}\n\n"
        f"Content:\n{text[:15000]}\n\n"
        f"Instructions:\n"
        f"Provide a concise, professional summary of this document. "
        f"Include key deliverables, project codes, progress indicators, "
        f"issues/risks mentioned, and pending tasks. Keep it under 200 words."
    )
    
    try:
        async with httpx.AsyncClient(timeout=90.0) as client:
            url = f"{base_url}/api/generate"
            payload = {
                "model": chat_model,
                "prompt": prompt,
                "stream": False,
                "options": {
                    "temperature": 0.3
                }
            }
            r = await client.post(url, json=payload)
            if r.status_code == 200:
                return r.json().get("response", "").strip()
            else:
                logger.error(f"Ollama generation error: {r.status_code} - {r.text}")
    except Exception as e:
        logger.error(f"Exception generating summary: {e}")
        
    return f"Document summary unavailable (LLM connection error)."

async def perform_ocr_on_image(image_bytes: bytes, file_name: str) -> str:
    """
    Performs OCR or extracts text description from an image using a vision model if available.
    """
    chat_model, _, vision_model = await select_models()
    base_url = await get_ollama_base_url()
    
    if not vision_model:
        return f"[Image uploaded: {file_name}. OCR is unavailable because no vision model is installed on the Ollama server. Please install llama3.2-vision or qwen2.5-vision to enable image reading.]"
        
    b64_image = base64.b64encode(image_bytes).decode("utf-8")
    prompt = "Extract and transcribe all text, project codes, diagrams, or tables visible in this image. Do not add conversational fluff, only transcribe the text."
    
    try:
        async with httpx.AsyncClient(timeout=90.0) as client:
            url = f"{base_url}/api/chat"
            payload = {
                "model": vision_model,
                "messages": [
                    {
                        "role": "user",
                        "content": prompt,
                        "images": [b64_image]
                    }
                ],
                "stream": False
            }
            r = await client.post(url, json=payload)
            if r.status_code == 200:
                res_data = r.json()
                return res_data.get("message", {}).get("content", "").strip()
            else:
                logger.error(f"Ollama vision error: {r.status_code} - {r.text}")
    except Exception as e:
        logger.error(f"Exception during image vision task: {e}")
        
    return f"[Image uploaded: {file_name}. Vision model failed to process this image.]"

async def ask_llm(question: str, context: str) -> str:
    """
    Answers a question about a document or project based on the provided context.
    """
    chat_model, _, _ = await select_models()
    base_url = await get_ollama_base_url()
    
    prompt = (
        f"You are ATLAS BOT, a helpful corporate assistant. Use the following context to answer the question.\n\n"
        f"Context:\n{context}\n\n"
        f"Question: {question}\n\n"
        f"Answer clearly and concisely based ONLY on the context. If the answer is not in the context, say so."
    )
    
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            url = f"{base_url}/api/generate"
            payload = {
                "model": chat_model,
                "prompt": prompt,
                "stream": False,
                "options": {
                    "temperature": 0.5
                }
            }
            r = await client.post(url, json=payload)
            if r.status_code == 200:
                return r.json().get("response", "").strip()
    except Exception as e:
        logger.error(f"Error in ask_llm: {e}")
    return "Failed to get response from LLM."
