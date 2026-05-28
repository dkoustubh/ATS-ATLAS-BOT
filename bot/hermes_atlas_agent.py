"""
Hermes Atlas Agent — wraps Nous Research Hermes AIAgent with Atlas domain tools.

Uses the installed hermes-agent library to spin up a tool-calling agent
backed by the local Ollama LLM. The agent can execute Python code to query
the Atlas database, search documents, and generate reports.

Usage:
    from bot.hermes_atlas_agent import atlas_agent
    response = await atlas_agent.ask("Summarize all department blockers")
"""
import logging
import os
from typing import Optional

from app.config import settings
from bot.atlas_tools_def import TOOL_DESCRIPTIONS

logger = logging.getLogger(__name__)


class AtlasHermesAgent:
    """
    Wraps a Hermes AIAgent instance configured for Atlas.

    Provides a simple `ask()` interface that sends a user query through the
    Hermes agent loop and returns the final response.
    """

    def __init__(self):
        self._agent = None
        self._initialized = False

    async def ensure_initialized(self):
        """Lazily initialize the Hermes AIAgent on first use."""
        if self._initialized:
            return

        try:
            from run_agent import AIAgent

            ollama_base = await self._get_ollama_base()
            model_name = os.getenv("OLLAMA_MODEL", "mistral:7b")

            system_prompt = (
                "You are ATLAS AGENT, an autonomous corporate assistant for the ATS ATLAS system. "
                "You have access to company project data, uploaded documents, employee records, "
                "and department statuses.\n\n"
                "YOUR CAPABILITIES:\n"
                "1. You can execute Python code via the execute_code tool to run complex queries.\n"
                "2. You have access to the following Python module for Atlas operations:\n"
                f"{TOOL_DESCRIPTIONS}\n\n"
                "HOW TO USE:\n"
                "1. For simple queries, use the web_search tool if you need current information.\n"
                "2. For Atlas-specific queries (projects, docs, depts, employees), "
                "write Python code using execute_code that imports and calls functions from "
                "bot.atlas_tools_def.\n"
                "3. You can also write raw SQL via atlas_db_query for custom reports.\n"
                "4. Always import db connection: from db.connection import db\n"
                "5. Always call await db.connect() before queries and await db.disconnect() after.\n\n"
                "STRUCTURED JSON DATA:\n"
                "All documents now go through a structured pipeline:\n"
                "  Upload → Parse (text + tables) → Qwen extracts structured JSON\n"
                "  → Stored in /Data/<ProjectCode_ProjectName>/ folder\n"
                "  → Stored in database as json_data column (JSONB)\n\n"
                "You can query structured data with:\n"
                '  atlas_query_structured(\'json_data->>\\\'vendor\\\' = \\\'SKF\\\'\')\n'
                "  atlas_get_project_structured('0022A252', 'Lumax')\n\n"
                "EXAMPLES:\n"
                '- "Show all projects in IT - Software": execute_code with atlas_list_projects("IT - Software")\n'
                '- "What is the status of project 0022A252?": execute_code with atlas_project_dashboard("0022A252")\n'
                '- "Find all documents with SKF as vendor": execute_code with atlas_query_structured("json_data->>\\\'vendor\\\' = \\\'SKF\\\'")\n'
                '- "Generate a department report": execute_code with atlas_department_summary("IT - Software")\n\n'
                "RULES:\n"
                "- Always use execute_code for database operations.\n"
                "- Connect and disconnect the database in your code.\n"
                "- Format responses clearly for Telegram users (use markdown).\n"
                "- If a query is ambiguous, ask clarifying questions.\n"
                "- Be concise but thorough."
            )

            self._agent = AIAgent(
                model=f"openai:{model_name}",
                base_url=f"{ollama_base}/v1",
                api_key="ollama",
                ephemeral_system_prompt=system_prompt,
                enabled_toolsets=["code_execution", "web", "file"],
                max_iterations=25,
                quiet_mode=True,
                verbose_logging=False,
            )

            self._initialized = True
            logger.info(
                f"Hermes Atlas Agent initialized with model={model_name}, base_url={ollama_base}/v1"
            )

        except ImportError as e:
            logger.error(f"Failed to import Hermes AIAgent: {e}")
            raise
        except Exception as e:
            logger.error(f"Failed to initialize Hermes Atlas Agent: {e}")
            raise

    async def _get_ollama_base(self) -> str:
        """Get the Ollama base URL from settings or config."""
        try:
            from rag.ollama import get_ollama_base_url
            return await get_ollama_base_url()
        except Exception:
            return os.getenv("OLLAMA_BASE_URL", "http://192.168.11.165:11434")

    async def ask(self, question: str, user_info: Optional[dict] = None) -> str:
        """
        Send a query to the Hermes Atlas Agent and get a response.

        Args:
            question: The user's query text.
            user_info: Optional dict with employee_name, department_name, etc.

        Returns:
            str: The agent's final response.
        """
        await self.ensure_initialized()

        try:
            context = ""
            if user_info:
                name = user_info.get("employee_name", "Unknown")
                dept = user_info.get("department_name", "Unknown")
                role = user_info.get("role", "employee")
                context = f"[User: {name}, Dept: {dept}, Role: {role}]\n"

            full_query = f"{context}{question}"
            response = await self._agent.chat(full_query)

            if not response or not response.strip():
                return "🤖 *Atlas Agent* completed the task but produced no text response."

            return response

        except Exception as e:
            logger.error(f"Hermes Atlas Agent error: {e}", exc_info=True)
            return f"🤖 *Atlas Agent Error:*\n```\n{str(e)}\n```"


atlas_agent = AtlasHermesAgent()
