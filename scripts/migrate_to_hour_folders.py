"""
Migrates existing chat files from:
  chat_cache/<dept>/<emp>/<date_str>/<hour>.json
to:
  chat_cache/<dept>/<emp>/<date_str>/<hour>/<hour>.json

Also generates HTML for each and syncs to NAS.
Run from project root:  python scripts/migrate_to_hour_folders.py
"""
import os
import sys
import json
import shutil
import asyncio
import logging

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bot.chat_logger import generate_chat_html, sync_chat_to_nas
from app.config import settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("migrate_chats")

async def main():
    cache_dir = settings.local_chat_cache_dir
    if not os.path.isdir(cache_dir):
        logger.error(f"Chat cache directory not found: {cache_dir}")
        return

    count = 0
    # Walk all directories looking for JSON files NOT inside an hour folder
    for root, dirs, files in os.walk(cache_dir):
        # Skip if root IS an hour folder (e.g. ends with 2PM, 12PM, etc.)
        # Hour folders contain only digits+AM/PM — heuristic: no underscore and matches like 2PM
        # Better: check if the root already has a subfolder with the same name as a json
        for fname in files:
            if not fname.endswith(".json") or fname.startswith("."):
                continue

            json_path = os.path.join(root, fname)
            parent_dir = os.path.basename(root)

            # If the file is named like 2PM.json and the parent is also 2PM, skip (already migrated)
            hour_candidate = fname.replace(".json", "")
            if parent_dir == hour_candidate:
                continue

            # This file is in the OLD structure — migrate
            hour_str = hour_candidate
            hour_dir = os.path.join(root, hour_str)
            os.makedirs(hour_dir, exist_ok=True)

            # Move JSON into hour subfolder
            new_json_path = os.path.join(hour_dir, fname)
            shutil.move(json_path, new_json_path)
            logger.info(f"Moved {json_path} -> {new_json_path}")

            # Move HTML if it exists alongside
            old_html = os.path.join(root, fname.replace(".json", ".html"))
            new_html_path = os.path.join(hour_dir, fname.replace(".json", ".html"))
            if os.path.exists(old_html):
                shutil.move(old_html, new_html_path)
                logger.info(f"Moved {old_html} -> {new_html_path}")

            # Read chat history and generate HTML if not already there
            if not os.path.exists(new_html_path):
                try:
                    with open(new_json_path, "r", encoding="utf-8") as f:
                        chat_history = json.load(f)
                except Exception as e:
                    logger.warning(f"Failed to read {new_json_path}: {e}")
                    continue

                if chat_history:
                    rel = os.path.relpath(hour_dir, cache_dir)
                    parts = rel.split(os.sep)
                    dept = parts[0] if len(parts) > 0 else "Unknown"
                    emp = parts[1] if len(parts) > 1 else "Unknown"
                    date_str = parts[2] if len(parts) > 2 else "Unknown"

                    html_content = generate_chat_html(chat_history, emp, dept, date_str)
                    with open(new_html_path, "w", encoding="utf-8") as f:
                        f.write(html_content)
                    logger.info(f"Generated {new_html_path}")
                    count += 1

                    # Sync to NAS
                    await sync_chat_to_nas(new_html_path, dept, emp, date_str, hour_str, os.path.basename(new_html_path))
                    # Also re-sync the JSON to ensure NAS has it in new location
                    await sync_chat_to_nas(new_json_path, dept, emp, date_str, hour_str, os.path.basename(new_json_path))
            else:
                # HTML exists, still sync to NAS in new location
                rel = os.path.relpath(hour_dir, cache_dir)
                parts = rel.split(os.sep)
                dept = parts[0] if len(parts) > 0 else "Unknown"
                emp = parts[1] if len(parts) > 1 else "Unknown"
                date_str = parts[2] if len(parts) > 2 else "Unknown"
                count += 1
                await sync_chat_to_nas(new_html_path, dept, emp, date_str, hour_str, os.path.basename(new_html_path))
                await sync_chat_to_nas(new_json_path, dept, emp, date_str, hour_str, os.path.basename(new_json_path))

    logger.info(f"Done. Processed {count} chat files.")

if __name__ == "__main__":
    asyncio.run(main())
