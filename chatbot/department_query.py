import logging
import re

logger = logging.getLogger(__name__)

# Patterns that indicate a department query
_DEPT_QUERY_RE = re.compile(
    r"(?:"
    r"updates?\s+(?:in|for|about|regarding|on|of)"
    r"|what(?:'s| is)\s+(?:the\s+)?(?:latest\s+)?(?:updates?|status|progress|happening|going|new)"
    r"(?:\s+in|\s+with|\s+on)?"
    r"|(?:how|what)\s+(?:is|are)\s+.+?\s+(?:doing|working|progressing)"
    r"|summar(?:y|ize)\s+(?:of|for|the\s+)?"
    r"|show\s+(?:me\s+)?(?:the\s+)?(?:latest\s+)?(?:updates?|status|activity)"
    r"|(?:give|get)\s+(?:me\s+)?(?:a\s+)?(?:summary|overview|update)"
    r"|department\s+(?:updates?|status|summary|activity|overview)"
    r"|team\s+(?:updates?|status|summary)"
    r"|what's\s+.+?\s+(?:up\s+to|working\s+on)"
    r")",
    re.IGNORECASE
)

# Known department names (loaded from DB on first call)
_known_departments: list[str] | None = None


async def _load_departments() -> list[str]:
    """Fetch all known department names from the DB."""
    global _known_departments
    if _known_departments is not None:
        return _known_departments
    try:
        from db.connection import db
        rows = await db.fetch("SELECT department_name FROM master_departments ORDER BY department_name")
        if rows:
            _known_departments = [r["department_name"] for r in rows]
            logger.info(f"Loaded {len(_known_departments)} departments: {_known_departments}")
            return _known_departments
    except Exception as e:
        logger.warning(f"Could not load departments from DB: {e}")
    _known_departments = []
    return _known_departments


def _extract_department(text: str, departments: list[str]) -> str | None:
    """Find which known department name (or substring) appears in the text."""
    lower = text.lower()
    # Score by match length (prefer longest match)
    scores = []
    for dept in departments:
        d_lower = dept.lower()
        if d_lower in lower:
            scores.append((len(d_lower), dept))
    if not scores:
        return None
    scores.sort(key=lambda x: (-x[0], x[1]))
    return scores[0][1]


def is_department_query(text: str) -> bool:
    """Quick regex check — does this look like a department query?"""
    return bool(_DEPT_QUERY_RE.search(text))


async def get_department_summary_text(dept_name: str) -> str:
    """Fetch project updates + recent uploads for a department.
    Returns a structured text block ready for LLM summarization."""
    from db.connection import db

    sql_updates = """
        SELECT DISTINCT ON (project_code) project_code, project_name, progress, comments, created_at
        FROM project_status_updates
        WHERE department_name = $1
        ORDER BY project_code, created_at DESC
        LIMIT 20;
    """
    sql_uploads = """
        SELECT file_name, project_code, project_name, employee_name, ai_summary, file_type, created_at
        FROM uploads
        WHERE department_name = $1
        ORDER BY created_at DESC
        LIMIT 10;
    """

    try:
        updates = await db.fetch(sql_updates, dept_name)
        uploads = await db.fetch(sql_uploads, dept_name)
    except Exception as e:
        logger.error(f"Department query DB error: {e}")
        return ""

    parts = [f"Department: {dept_name}"]

    if updates:
        parts.append("\n--- Latest Project Status Updates ---")
        for u in updates:
            pct = u["progress"] or "N/A"
            cmt = u["comments"] or "No comments"
            parts.append(f"  • {u['project_code']} {u['project_name']} — {pct}: {cmt}")
    else:
        parts.append("\n--- No project status updates found for this department.")

    if uploads:
        parts.append("\n--- Recent Document Uploads ---")
        for up in uploads:
            summary = up["ai_summary"] or "No summary"
            # Truncate long summaries
            if len(summary) > 300:
                summary = summary[:297] + "..."
            parts.append(f"  • {up['file_name']} ({up['file_type']}) by {up['employee_name']}")
            parts.append(f"    Project: {up['project_code']} {up['project_name']}")
            parts.append(f"    Summary: {summary}")
    else:
        parts.append("\n--- No recent document uploads for this department.")

    return "\n".join(parts)
