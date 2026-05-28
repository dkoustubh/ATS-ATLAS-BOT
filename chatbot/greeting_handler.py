import re
import logging

logger = logging.getLogger(__name__)

PREDEFINED_QA: list[tuple[re.Pattern, str]] = [
    # Greetings
    (re.compile(r"^\s*hello\s*[.!]*\s*$", re.I), "Hello! How can I help?"),
    (re.compile(r"^\s*hi\s*[.!]*\s*$", re.I), "Hi there!"),
    (re.compile(r"^\s*good\s+morning\s*[.!]*\s*$", re.I), "Good morning! What's up?"),
    (re.compile(r"^\s*good\s+evening\s*[.!]*\s*$", re.I), "Good evening! How can I help?"),
    (re.compile(r"^\s*good\s+afternoon\s*[.!]*\s*$", re.I), "Good afternoon! What can I do for you?"),
    (re.compile(r"^\s*good\s+day\s*[.!]*\s*$", re.I), "Good day! What do you need?"),

    # How are you
    (re.compile(r"how\s+(?:are\s+)?(?:you|ya|u|doing)", re.I), "I'm good, ready to help!"),

    # What can you do / who are you
    (re.compile(r"what\s+can\s+you\s+do", re.I), (
        "I can help with:\n"
        "- **Department updates** — latest activities, blockers, approvals\n"
        "- **RFQ analysis** — item quantities, pricing, vendor details\n"
        "- **Project summaries** — status, progress, issues\n"
        "- **Document search** — find old RFQs, POs, and reports\n"
        "- **Vendor information** — supplier details, past orders\n"
        "- **Company queries** — project codes, departments, employees"
    )),
    (re.compile(r"(?:who|what)\s+(?:are|is)\s+you", re.I), (
        "I'm the **ATLAS AI assistant** — I manage company info, RFQs, projects, and department activities."
    )),
    (re.compile(r"are\s+you\s+(?:an\s+)?ai", re.I), "Yes, I'm an AI built for company operations."),

    # Capabilities
    (re.compile(r"(?:can\s+you\s+)?summarize\s+(?:documents?|files?|pdf)", re.I), "Yes, I can analyze uploaded RFQs, PDFs, PPTs, and other documents."),
    (re.compile(r"(?:can\s+you\s+)?search\s+(?:old\s+)?rfq", re.I), (
        "Yes, I can search historical RFQs and identify related projects, vendors, and components."
    )),
    (re.compile(r"(?:can\s+you\s+)?(?:find|show)\s+similar\s+(?:projects?|rfq)", re.I), (
        "I can compare uploaded RFQs with historical project data and identify similar projects."
    )),
    (re.compile(r"(?:show|find)\s+vendor\s+details?", re.I), (
        "Please specify the vendor or project name you want to search for."
    )),

    # Help
    (re.compile(r"^\s*help\s*[.!]*\s*$", re.I), (
        "You can:\n"
        "- **Upload** RFQs, PDFs, and documents for analysis\n"
        "- **Ask questions** about projects, RFQs, and vendors\n"
        "- **Search** historical data by project code or vendor\n"
        "- **View** department summaries and updates\n"
        "- **Analyze** vendor details and component pricing"
    )),
    (re.compile(r"how\s+(?:do|can)\s+i\s+(?:upload|send|share)", re.I), (
        "You can upload PDFs, DOCX, PPTX, Excel files, and images directly in this chat."
    )),
    (re.compile(r"what\s+(?:files|formats|types)\s+(?:do\s+you\s+)?support", re.I), (
        "Supported formats include **PDF, DOCX, PPTX, XLSX, TXT**, and image files."
    )),
    (re.compile(r"how\s+(?:does\s+this\s+)?work", re.I), (
        "Just send me a message or upload a document. I'll analyze the content and answer your questions."
    )),

    # Department
    (re.compile(r"what\s+is\s+\w+\s+(?:working|doing)\s+on", re.I), (
        "I can provide the latest updates and ongoing activities from that department. "
        "Please specify which department you're interested in."
    )),
    (re.compile(r"which\s+department\s+has\s+(?:issues|blockers|problems)", re.I), (
        "I can summarize current blockers, delays, and pending issues across departments."
    )),
    (re.compile(r"(?:show|list)\s+pending\s+(?:approvals?|tasks?)", re.I), (
        "I can list pending approvals and dependencies from department updates."
    )),
    (re.compile(r"summarize\s+(?:today'?s?|latest|recent)\s+updates?", re.I), (
        "I can generate a summary of all department activities and important updates for today."
    )),

    # RFQ queries
    (re.compile(r"how\s+many\s+(?:bolts?|items?|parts?)", re.I), (
        "Please upload or specify the RFQ document so I can analyze the quantities accurately."
    )),

    # Thanks / goodbye
    (re.compile(r"^(?:thanks?|thank\s+you|ty|thx)\s*[.!]*\s*$", re.I), "You're welcome! Let me know if you need anything else."),
    (re.compile(r"^(?:bye|goodbye|see\s+you|cya)\s*[.!]*\s*$", re.I), "Goodbye! Feel free to reach out anytime."),
    (re.compile(r"^(?:ok|okay|k|got\s+it|understood)\s*[.!]*\s*$", re.I), "Great! Let me know if you need anything else."),
]


def get_predefined_reply(text: str) -> str | None:
    """Check if the message matches a predefined Q&A pattern.
    Returns the reply string or None."""
    clean = text.strip()
    for pattern, reply in PREDEFINED_QA:
        if pattern.match(clean):
            return reply
    return None
