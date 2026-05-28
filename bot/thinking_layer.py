import logging
import json
import httpx
from typing import Optional, TypedDict
from rag.ollama import get_ollama_base_url, select_models

logger = logging.getLogger(__name__)

class UserIntent(TypedDict):
    intent: str  # 'command', 'query_history', 'rag_ask', 'general_chat'
    command: Optional[str]
    parameters: dict
    corrected_text: str
    confidence: float

async def analyze_user_intent(message_text: str, user_role: str) -> UserIntent:
    """
    Parses arbitrary user text, corrects spelling/phrasing, and determines intent.
    Interfaces with Ollama on the GPU workstation.
    """
    base_url = await get_ollama_base_url()
    chat_model, _, _, _ = await select_models()
    
    # System prompt to guide the LLM to act as a thinking layer
    system_prompt = (
        "You are the Thinking Layer of ATLAS BOT. Your job is to intercept user messages "
        "and classify them into a structured JSON format. You must correct spelling and "
        "grammar while preserving the original meaning.\n\n"
        "INTENT CLASSIFICATIONS:\n"
        "1. 'general_chat': Greetings, pleasantries, casual conversation, social questions, "
        "or anything that is NOT about project documents, procurement data, or the knowledge base. "
        "Examples: 'how are you', 'what's up', 'good morning', 'who are you', "
        "'what can you do', 'thank you', 'bye', 'help me', 'tell me a joke'.\n"
        "   - The corrected_text should be the original message.\n"
        "2. 'rag_ask': The user is asking a question about document content, project data, "
        "purchase orders, RFQs, vendors, amounts, items, or any knowledge base content. "
        "Examples: 'what is the total amount in PO 1234', 'find documents with SKF', "
        "'show me RFQs from Elitehubs', 'what items are in this PO'.\n"
        "   - The corrected text should be the optimized query for RAG.\n"
        "3. 'query_history': The user is asking about their own activity or logs "
        "(e.g., 'what did I upload yesterday?', 'show me my files').\n"
        "   - Extract parameters like timeframes (yesterday, last week, specific date).\n"
        "4. 'command': ONLY when the user explicitly wants a bot action "
        "(upload, dashboard, settings, help). Use this ONLY for action requests, "
        "NOT for questions about documents.\n"
        "   - Map to known commands: /upload, /dashboard, /settings, /help\n\n"
        "IMPORTANT RULE: When in doubt, prefer 'general_chat' over 'rag_ask'. "
        "Only classify as 'rag_ask' if the message is clearly about documents or project data.\n\n"
        "OUTPUT FORMAT:\n"
        "You MUST respond ONLY with a valid JSON object. Do not include markdown blocks or conversational text.\n"
        "{\n"
        "  \"intent\": \"command\" | \"query_history\" | \"rag_ask\" | \"general_chat\",\n"
        "  \"command\": \"/upload\" | \"/dashboard\" | \"/settings\" | \"/help\" | null,\n"
        "  \"parameters\": { \"timeframe\": \"yesterday\" | \"last_week\" | \"specific_date\" | null, \"query\": \"...\" },\n"
        "  \"corrected_text\": \"The grammatically corrected version of the user's input\",\n"
        "  \"confidence\": 0.0 to 1.0\n"
        "}\n"
    )
    
    user_prompt = f"User Message: {message_text}\nUser Role: {user_role}\n\nAnalyze the intent and return JSON."
    
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            url = f"{base_url}/api/generate"
            payload = {
                "model": chat_model,
                "prompt": f"{system_prompt}\n\n{user_prompt}",
                "stream": False,
                "format": "json",
                "options": {
                    "temperature": 0.0
                }
            }
            r = await client.post(url, json=payload)
            if r.status_code == 200:
                response_text = r.json().get("response", "").strip()
                return json.loads(response_text)
            else:
                logger.error(f"Thinking Layer API error: {r.status_code} - {r.text}")
    except Exception as e:
        logger.error(f"Error in analyze_user_intent: {e}")
    
    # Fallback: Simple regex/rule-based matching if LLM fails
    return {
        "intent": "general_chat",
        "command": None,
        "parameters": {},
        "corrected_text": message_text,
        "confidence": 0.0
    }
