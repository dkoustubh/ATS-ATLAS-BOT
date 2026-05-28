import httpx
import base64
import re
import logging
from app.config import settings

logger = logging.getLogger(__name__)

# Fallback defaults
DEFAULT_FAST_MODEL = "tinyllama"
DEFAULT_SMART_MODEL = "mistral:7b"
DEFAULT_EMBEDDING_MODEL = "nomic-embed-text:latest"

_cached_ollama_url = None
_selected_fast_model = None
_selected_smart_model = None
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
    Selects the best available models.
    - Fast Model: For intent analysis and simple chat (lowest latency).
    - Smart Model: For complex reasoning, summaries, and RAG (highest quality).
    - Embedding Model: For vector search.
    - Vision Model: For OCR.
    """
    global _selected_fast_model, _selected_smart_model, _selected_embed_model, _selected_vision_model
    
    if _selected_fast_model and _selected_smart_model:
        return _selected_fast_model, _selected_smart_model, _selected_embed_model, _selected_vision_model
        
    models = await get_available_models()
    
    fast_model = DEFAULT_FAST_MODEL
    smart_model = DEFAULT_SMART_MODEL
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

        # Filter candidates — exclude coder, vision, vl, embed models
        chat_candidates = [m for m in models if "mistral" in m or "llama" in m or "qwen" in m or "gemma" in m or "phi" in m]
        chat_candidates = [m for m in chat_candidates if "embed" not in m and "vision" not in m and "vl" not in m]
        chat_candidates = [m for m in chat_candidates if "coder" not in m.lower()]
        
        if chat_candidates:
            chat_candidates.sort(key=get_model_size_rank)
            fast_model = chat_candidates[0]
            
            # Select Smart Model: prefer general chat models, largest available
            smart_candidates = [m for m in chat_candidates if get_model_size_rank(m) >= 3]
            # Remove coder/specialised models from smart consideration
            non_coder = [m for m in smart_candidates if "coder" not in m.lower()]
            if non_coder:
                smart_model = non_coder[-1]
            elif smart_candidates:
                smart_model = smart_candidates[-1]
            else:
                smart_model = chat_candidates[-1]
        else:
            non_embed = [m for m in models if "embed" not in m]
            if non_embed:
                non_embed.sort(key=get_model_size_rank)
                fast_model = non_embed[0]
                smart_model = non_embed[-1]
            else:
                fast_model = models[0] if models else DEFAULT_FAST_MODEL
                smart_model = models[0] if models else DEFAULT_SMART_MODEL

        # Check for vision model
        vision_candidates = [m for m in models if "vision" in m or "vl" in m or "llava" in m or "minicpm" in m]
        if vision_candidates:
            vision_model = vision_candidates[0]
            
    _selected_fast_model = fast_model
    _selected_smart_model = smart_model
    _selected_embed_model = embed_model
    _selected_vision_model = vision_model
    
    return fast_model, smart_model, embed_model, vision_model

async def get_embedding(text: str) -> list[float]:
    """
    Generates text embeddings using nomic-embed-text (768 dimensions).
    """
    _, embed_model, _, _ = await select_models()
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
    chat_model, _, _, _ = await select_models()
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
    chat_model, _, _, vision_model = await select_models()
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

async def rephrase_query(raw_text: str) -> str:
    """
    Rephrases incomplete/typo user queries into clear complete questions.
    Uses a fast model (tinyllama) with strict prompt.
    If rephrase produces an answer instead of a question, returns raw text.
    """
    fast_model, _, _, _ = await select_models()
    base_url = await get_ollama_base_url()
    prompt = (
        f"Fix typos and incomplete phrases in this user question. "
        f"Output ONLY the corrected question. Do not answer it.\n\n"
        f"User: {raw_text}\n\n"
        f"Corrected question:"
    )
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.post(f"{base_url}/api/generate", json={
                "model": fast_model,
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": 0.0}
            })
            if r.status_code == 200:
                result = r.json().get("response", "").strip()
                # If result looks like an answer (contains dollar, rupees, etc), reject it
                if any(word in result.lower() for word in ["$", "rs", "rupees", "inr", "answer"]):
                    return raw_text
                return result
    except Exception as e:
        logger.warning(f"Rephrase failed: {e}")
    return raw_text


def _get_keywords(text: str) -> list[str]:
    """Extract meaningful keywords from a question, excluding stop words."""
    stop_words = {
        'the', 'a', 'an', 'is', 'are', 'was', 'were', 'be', 'been',
        'in', 'on', 'at', 'to', 'for', 'of', 'with', 'by', 'from',
        'any', 'there', 'it', 'this', 'that', 'do', 'does', 'did',
        'what', 'which', 'who', 'how', 'when', 'where', 'why', 'or',
        'and', 'not', 'no', 'yes', 'if', 'about', 'mention', 'said',
        'name', 'called', 'has', 'have', 'had', 'can', 'will', 'would',
        'could', 'should', 'may', 'might', 'shall', 'please', 'tell',
        'need', 'contains', 'contain', 'content', 'context', 'mentioned',
        'following', 'above', 'below', 'provide', 'information', 'database',
        'answer', 'question', 'list', 'show', 'give', 'tell', 'find',
        'looking', 'related', 'regarding', 'regard', 'fan',
    }
    words = re.findall(r'[A-Za-z0-9]+', text.lower())
    return list({w for w in words if w not in stop_words and len(w) > 2})


def _has_keywords_in_context(context: str, keywords: list[str]) -> bool:
    """Check if any of the keywords appear in the context string."""
    lower_ctx = context.lower()
    for kw in keywords:
        if kw in lower_ctx:
            return True
    return False


_PO_ROW_RE = re.compile(
    r'^\s*\d+\s+\d+\s+.+?'
    r'\s+NO\s+\d+/\d+/\d+\s+'
    r'[\d.]+\s+[\d.]+\s+(?:\d+\.\d+\s+)?[\d.]+'
)


def _format_po_rows(lines: list[str]) -> str | None:
    """Convert dense PO table rows into a readable bulleted list."""
    formatted = []
    for line in lines:
        m = re.match(
            r'\s*(\d+)\s+(\d+)\s+(.+?)'
            r'\s+NO\s+\d+/\d+/\d+\s+([\d.]+)\s+([\d.]+)\s+(?:\d+\.\d+\s+)?([\d.]+)',
            line
        )
        if m:
            item_code = m.group(2)
            description = m.group(3).strip()
            qty = m.group(4)
            rate = m.group(5)
            amount = m.group(6)
            formatted.append(
                f"- Item `{item_code}`: {description} | Qty: {qty} | Rate: ₹{rate} | Amount: ₹{amount}"
            )
    if formatted:
        return "[ITEMS]\n" + "\n".join(formatted)
    return None


def _extract_relevant_lines(context: str, question: str) -> str | None:
    """Find lines in context that contain keywords from the question.
    Returns focused context, or None if no keywords match in context.
    
    When PO table rows exist in the document, appends them in a readable
    bullet-list format so the LLM can parse item data even when keywords
    only match metadata headers.
    """
    keywords = _get_keywords(question)
    if not keywords:
        return None

    if not _has_keywords_in_context(context, keywords):
        return None

    lines = context.split('\n')
    matched_indices = set()
    has_po_rows = False

    for i, line in enumerate(lines):
        line_lower = line.lower()
        for kw in keywords:
            if kw in line_lower:
                matched_indices.add(i)
                for j in range(max(0, i-3), min(len(lines), i+4)):
                    matched_indices.add(j)
                break
        if not has_po_rows and _PO_ROW_RE.match(line):
            has_po_rows = True

    if not matched_indices:
        return None

    matched_lines = [lines[i] for i in sorted(matched_indices)]
    focused = '\n'.join(matched_lines)

    # Append readable PO item list when the document has table rows
    if has_po_rows:
        po_formatted = _format_po_rows([l for l in lines if _PO_ROW_RE.match(l)])
        if po_formatted:
            focused += "\n\n" + po_formatted

    logger.info(f"Focused context from {len(lines)} to {len(matched_lines)} lines using keywords: {keywords}")
    return focused


async def ask_llm(question: str, context: str) -> str:
    """
    Answers a question about a document or project based on the provided context.
    Short-circuits to 'I don't know' when the question's keywords don't appear in context.
    Also searches NAS raw text files for keyword matches to supplement context.
    """
    chat_model, _, _, _ = await select_models()
    base_url = await get_ollama_base_url()
    
    keywords = _get_keywords(question)
    
    # --- Step 1: Search NAS raw text files for keyword matches ---
    nas_context = ""
    nas_matches: list[dict] = []
    if keywords:
        if not _has_keywords_in_context(context, keywords):
            logger.info(f"Keywords {keywords} not found in PG context — checking NAS raw texts")
        from rag.nas_client import search_raw_texts_on_nas
        try:
            nas_matches = await search_raw_texts_on_nas(keywords)
            if nas_matches:
                parts = []
                for nr in nas_matches[:3]:
                    parts.append(
                        f"[NAS: {nr['project']}/{nr['filename']} "
                        f"(matched: {', '.join(nr['matched_keywords'])})]\n{nr['snippet']}"
                    )
                nas_context = "\n\n".join(parts)
                logger.info(f"Found {len(nas_matches)} NAS raw text matches for keywords: {keywords}")
        except Exception as e:
            logger.warning(f"NAS search error: {e}")

    # Abort if no source has the keywords
    has_pg = _has_keywords_in_context(context, keywords)
    if keywords and not has_pg and not nas_context:
        return "I don't have that information in the database."

    # --- Step 2: Build focused source ---
    focused = _extract_relevant_lines(context, question)
    source_parts = []
    if focused:
        source_parts.append(focused)
    if nas_context:
        source_parts.append(f"[NAS RAW TEXT MATCHES]\n{nas_context}")
    source = "\n\n".join(source_parts) if source_parts else (context if not nas_context else nas_context)
    
    # --- Step 3: Simple lookup questions — direct string matching, no LLM ---
    if keywords:
        is_presence = re.search(
            r'\b(is there|does\s+\w+\s+(have|contain|include|mention)|is\s+\w+\s+mentioned|any)\b',
            question, re.IGNORECASE
        )
        if is_presence:
            # Gather all text that contains keywords
            all_text = source
            if nas_matches:
                all_text += "\n" + "\n".join(nr.get("snippet", "") for nr in nas_matches)
            found_lines = []
            for line in all_text.split('\n'):
                line_lower = line.lower()
                if any(kw in line_lower for kw in keywords):
                    found_lines.append(line.strip())
            if found_lines:
                # Pick best keyword: prefer ones with digits (model no.), then longest
                sorted_kw = sorted(keywords, key=lambda k: (not bool(re.search(r'\d', k)), -len(k), k))
                display_kw = sorted_kw[0].upper() if sorted_kw else keywords[0].capitalize()

                # Find the first actual PO table line (prefer over NAS metadata headers)
                po_line = ""
                for fl in found_lines:
                    fl_s = fl.strip()
                    if re.match(r'^\s*\d+\s+\d+\s+', fl_s):
                        po_line = fl_s
                        break
                if not po_line:
                    po_line = found_lines[0].strip()

                item_detail = ""
                m = re.match(
                    r'\s*(\d+)\s+(\d+)\s+(.+?)'
                    r'\s+NO\s+\d+/\d+/\d+\s+([\d.]+)\s+([\d.]+)\s+(?:\d+\.\d+\s+)?([\d.]+)',
                    po_line
                )
                if m:
                    item_code = m.group(2)
                    description = m.group(3).strip()
                    qty = m.group(4)
                    rate = m.group(5)
                    amount = m.group(6)
                    # Collect continuation lines (deduped, non-item-code, non-NAS-metadata)
                    cont = []
                    seen = set()
                    for cl in found_lines:
                        cl_s = cl.strip()
                        if cl_s == po_line or cl_s in seen:
                            continue
                        seen.add(cl_s)
                        if re.match(r'^\d+\s+\d+\s+', cl_s):
                            break
                        if cl_s.startswith('[NAS:') or cl_s.startswith('NAS:'):
                            continue
                        cont.append(cl_s)
                    if cont:
                        description += " " + " ".join(cont)
                    item_detail = (
                        f"Item Code `{item_code}` — **{description}**"
                        f" (Qty: {qty}, Rate: ₹{rate}, Amount: ₹{amount})"
                    )
                else:
                    item_detail = f"`{po_line}`"

                # Extract project/source info
                source = ""
                if nas_matches:
                    nr = nas_matches[0]
                    proj = nr.get("project", "")
                    fname = nr.get("filename", "").replace("_raw.txt", "")
                    source = f"Project **{proj}** — `{fname}`"
                else:
                    for line in context.split('\n'):
                        if 'Project:' in line:
                            source = line.strip()
                            break
                    if not source:
                        source = "Unknown source document"

                return (
                    f"**Yes**, **{display_kw}** is mentioned in the documents.\n\n"
                    f"{item_detail}\n\n"
                    f"*Source:* {source}"
                )
            return "I don't have that information in the database."
    
    # --- Step 4: Complex questions — use LLM ---
    max_ctx = 3000
    truncated = source if len(source) <= max_ctx else source[:max_ctx] + "\n...[truncated]"
    
    system = (
        "You are ATLAS AI, an enterprise company assistant.\n\n"
        "Your responsibilities:\n"
        "- Answer only from the provided document context.\n"
        "- Do not hallucinate or invent information.\n"
        "- If the context does not contain the answer, say "
        "\"I don't have that information in the database.\"\n"
        "- Be concise and professional.\n"
        "- Use markdown bold (**) for numbers, amounts, "
        "project codes, and important values.\n"
        "- List items with bullet points when describing multiple entries."
    )
    prompt = (
        f"--- DOCUMENT ---\n{truncated}\n--- END DOCUMENT ---\n\n"
        f"Question: {question}\n\n"
        f"Based on the document above, answer concisely."
    )
    
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            url = f"{base_url}/api/generate"
            payload = {
                "model": chat_model,
                "prompt": f"{system}\n\n{prompt}",
                "stream": False,
                "options": {
                    "temperature": 0.0
                }
            }
            r = await client.post(url, json=payload)
            if r.status_code == 200:
                return r.json().get("response", "").strip()
    except Exception as e:
        logger.error(f"Error in ask_llm: {e}")
    return "Failed to get response from LLM."
