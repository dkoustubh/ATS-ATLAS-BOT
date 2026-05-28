import re
import logging

from chatbot.department_query import is_department_query

logger = logging.getLogger(__name__)

GREETING = "greeting"
CASUAL_CHAT = "casual_chat"
HELP = "help"
INCOMPLETE = "incomplete"
DEPT_QUERY = "dept_query"
QUERY = "query"  # Everything else → RAG

_GREETING_RE = re.compile(
    r"^\s*(?:"
    r"hi|hello|hey|heyy?|heya|sup|yo|howdy|namaste"
    r"|how\s+(?:are\s+)?(?:you|ya|u)(?:\s+doing|\s+going)?"
    r"|how\s+(?:are\s+)?(?:doing|going)"
    r"|how's\s+(?:it\s+)?(?:going|everything|life)"
    r"|how\s+is\s+(?:it\s+)?(?:going|everything|life)"
    r"|howz\s+(?:it\s+)?(?:going|everything)"
    r"|how\s+you\s+doing"
    r"|what's\s+up|whats\s+up"
    r"|what\s+are\s+you\s+(?:up\s+to|doing)"
    r"|good\s+(?:morning|afternoon|evening|day)"
    r"|wyd|wbu|hbu|gn|gm|gtg"
    r"|nice\s+to\s+meet\s+you"
    r"|long\s+time\s+no\s+see"
    r"|wassup|whassup|whatsup"
    r")\s*[.!?]*\s*$",
    re.IGNORECASE
)

_CASUAL_RE = re.compile(
    r"^\s*(?:"
    r"(?:who|what)\s+(?:are|is)\s+you"
    r"|are\s+you\s+(?:an\s+)?ai"
    r"|thanks?(?:\s+you)?|thank\s+you|ty|thx"
    r"|ok|okay|k|got\s+it|understood"
    r"|no(?:t)?\s+(?:nothing|nevermind|worries)"
    r"|bye|goodbye|see\s+you|cya|good\s+night"
    r"|nice|great|awesome|cool|perfect"
    r"|can\s+you\s+(?:summarize|analyse|analyze|read|review)"
    r")\s*[.!]*\s*$",
    re.IGNORECASE
)

_HELP_RE = re.compile(
    r"^\s*(?:"
    r"help"
    r"|what\s+can\s+you\s+do"
    r"|how\s+(?:do|can)\s+i\s+(?:upload|use|start|ask)"
    r"|what\s+(?:\w+\s+)*?(?:files?|formats?|types?|documents?)\s+(?:do\s+you\s+)?support"
    r"|how\s+(?:does\s+this\s+)?work"
    r"|(?:show\s+)?commands?"
    r"|features?|capabilities?"
    r")\s*[.?]*\s*$",
    re.IGNORECASE
)

_INCOMPLETE_RE = re.compile(
    r"^[^a-zA-Z0-9\s]+$"                              # Only symbols
    r"|^(?:asdf|qwerty|test|abc|xyz|lorem|ipsum)\w*$",  # Gibberish starters
    re.IGNORECASE
)


def classify_intent(text: str) -> str:
    """Classify user message intent using regex patterns.
    Returns one of the intent constants."""
    clean = text.strip()

    # Greetings first (fast path, no false positives on short words)
    if _GREETING_RE.match(clean):
        return GREETING

    # Help (specific phrases about bot capabilities)
    if _HELP_RE.match(clean):
        return HELP

    # Casual chat (thanks, bye, who-are-you, etc.)
    if _CASUAL_RE.match(clean):
        return CASUAL_CHAT

    # Gibberish / symbols only
    if _INCOMPLETE_RE.match(clean):
        return INCOMPLETE

    # Department queries (updates in X, summary of Y)
    if is_department_query(clean):
        return DEPT_QUERY

    # Everything else goes to the RAG pipeline
    return QUERY
