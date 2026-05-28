"""
One-time script: generates HTML chat views for all existing JSON chat log files.
Run from project root:  python scripts/generate_chat_html_for_existing.py
"""
import os
import sys
import json
import asyncio
import logging

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bot.chat_logger import generate_chat_html, sync_chat_to_nas
from app.config import settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("generate_chat_html")

async def main():
    cache_dir = settings.local_chat_cache_dir
    if not os.path.isdir(cache_dir):
        logger.error(f"Chat cache directory not found: {cache_dir}")
        return

    count = 0
    for root, dirs, files in os.walk(cache_dir):
        for fname in files:
            if not fname.endswith(".json") or fname.startswith("."):
                continue

            json_path = os.path.join(root, fname)
            # Check if HTML already exists for this file
            html_name = fname.replace(".json", ".html")
            html_path = os.path.join(root, html_name)
            if os.path.exists(html_path):
                continue

            # Read chat history
            try:
                with open(json_path, "r", encoding="utf-8") as f:
                    chat_history = json.load(f)
            except Exception as e:
                logger.warning(f"Failed to read {json_path}: {e}")
                continue

            if not chat_history:
                continue

            # Parse path: chat_cache/<dept>/<emp>/<date_str>/<hour>.json
            rel = os.path.relpath(root, cache_dir)
            parts = rel.split(os.sep)
            dept = parts[0] if len(parts) > 0 else "Unknown"
            emp = parts[1] if len(parts) > 1 else "Unknown"
            date_str = parts[2] if len(parts) > 2 else "Unknown"

            # Generate HTML
            try:
                html_content = generate_chat_html(chat_history, emp, dept, date_str)
                with open(html_path, "w", encoding="utf-8") as f:
                    f.write(html_content)
                logger.info(f"Generated {html_path}")
                count += 1

                # Sync to NAS
                await sync_chat_to_nas(html_path, dept, emp, date_str, html_name)
            except Exception as e:
                logger.error(f"Error generating HTML for {json_path}: {e}")

    logger.info(f"Done. Generated {count} HTML files.")

if __name__ == "__main__":
    asyncio.run(main())
