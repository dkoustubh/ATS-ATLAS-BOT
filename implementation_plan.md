Technical Implementation Plan: Natural Language Thinking Layer & Advanced Metadata Extractor
This plan covers the design and implementation of Phase 3 Advanced features:

Natural Language / Query Interception Layer (Thinking Layer): Parses arbitrary user text, corrects spelling mistakes/phrasing issues using the local GPU workstation LLM, determines intent, and executes corresponding commands or dynamic log queries (e.g., "show me what did I upload yesterday").
Dedicated /Files Directory on NAS: Reorganizes NAS file structure to /ATS ATLAS BOT/Files/<department_name>/<employee_name>/<filename>.
Advanced Metadata Extractor: Parsers and analyzes uploaded documents in any form (PDF, PPTX, XLSX, HTML, Images, SVG) to compile comprehensive structural and AI-enriched metadata.
Sidecar metadata.json on NAS: Automatically generates and uploads a <filename>.metadata.json sidecar next to every uploaded document on the NAS.
RAG & Postgres Metadata Enhancements: Stores the metadata in a new metadata JSONB column in PostgreSQL and utilizes it for highly focused RAG context and user-habit profiling.
User Review Required
IMPORTANT

GPU Workstation Performance & Timeout Controls: Intercepting every text message with an LLM prompt ("Thinking Layer") requires very fast inference to maintain low chat latency. We will use the optimized tinyllama:latest or qwen2.5 model on your NVIDIA RTX PRO 6000 Workstation (96 GB VRAM) to keep latency under 1 second. We will add a fast-path cache and heuristic bypass (e.g., directly executing clear slash commands) so that regular bot operations are never slowed down.

NOTE

Metadata Schema: The metadata.json sidecar will contain structural details (file size, page counts, sheet names) and AI details (extracted entities like clients, vendors, values, document classification, and RAG keywords). This rich structure will also be mirrored in the PostgreSQL database in a new metadata JSONB column to support fast searches.

Open Questions
Passcode Settings: Should there be a fallback method in case the local LLM on the workstation is offline? We will implement a seamless regex/rule-based fallback that handles standard command matching if the LLM fails to respond, ensuring the bot remains 100% operational.
SVG/HTML Extraction style: For SVG files, should we parse the text strings directly or run vision-based OCR? We will implement text-string XML parsing first, falling back to treating it as an image for vision-based descriptions if text content is missing.
Proposed Changes
Mermaid diagram
1. Root / Database
[MODIFY] 
schema.sql
Add a metadata JSONB column to the uploads table to store structured document metadata directly in the database.
Create a GIN index on uploads(metadata) to enable sub-millisecond queries on metadata properties.
2. Natural Language Thinking Layer
[NEW] 
thinking_layer.py
Create a dedicated module that interfaces with Ollama on the GPU workstation.
Implements analyze_user_intent(message_text: str, user_role: str):
Prompts the LLM to correct spelling, rephrase grammatically, classify intent (e.g., command, query_history, rag_ask, general_chat), and extract parameters.
Detects chronological queries (e.g., "yesterday", "last week", "particular project") and compiles them into structured queries.
Returns a structured JSON output representing the user's intent.
[MODIFY] 
handlers.py
Update text_message_handler to route incoming plain text through the ThinkingLayer.
If a slash command equivalent is detected (e.g., user says "i want to upload" -> mapped to /upload), invoke the corresponding command handler directly.
If a log query intent is detected (e.g., "what did I upload yesterday?"), dynamically query the database/interactions and output a structured markdown summary table.
Fallback cleanly to standard RAG if no commands or log queries match.
3. Advanced Document Parser & Metadata Extractor
[MODIFY] 
parser.py
Add support for parsing HTML (stripping tags, extracting headers/metadata).
Add support for parsing SVG (extracting raw XML descriptions, text anchors, and styling tags).
Enhance image OCR capability by passing base64 images directly into Ollama vision models with high-fidelity prompts.
[NEW] 
metadata_extractor.py
Create extract_document_metadata(file_bytes: bytes, filename: str, uploader_info: dict, comments: str) -> dict:
File Structure: Calculates file size, word count, extension, and content type.
Document Type Specifics: Extracts page count (PDF), slide count (PPTX), sheet names and row counts (XLSX), image dimensions.
AI Analysis: Prompts Ollama to extract key metadata entities from the parsed text:
Key Entities: Clients, Vendors, Project Codes, Total Values, Key Dates.
Classification: Proposal, Technical Specification, Minutes of Meeting, Invoice, etc.
RAG Keywords: List of 5-10 primary lookup tags.
Brief AI summary.
4. Synology NAS Reorganization
[MODIFY] 
nas_client.py
Create a new folder named Files in the Synology root folder.
Update upload_file_to_nas to accept the new /ATS ATLAS BOT/Files/<dept>/<emp_name>/ target directory structure.
Add upload_metadata_sidecar(file_bytes: bytes, original_filename: str, dept: str, emp_name: str) to generate the sidecar .metadata.json and upload it next to the original document.
[MODIFY] 
indexer.py
Update index_uploaded_file to:
Execute the Advanced Document Parser and Metadata Extractor.
Trigger the creation and upload of the metadata.json sidecar to the NAS.
Save the rich metadata dictionary into the new JSONB column in the uploads database table.
Verification Plan
Automated Tests
Create a dedicated verification script scratch/test_thinking_and_metadata.py:
Simulates the Natural Language Interception Layer with fuzzy inputs (e.g., "shwo me uploads from yesturday" or "i want to ask rag about Lumax").
Validates intent classification, spelling correction, and argument extraction.
Uploads various file types (PDF, XLSX, PPTX, HTML, SVG, Image) and checks that:
The files are saved under /ATS ATLAS BOT/Files/<dept>/<emp>/.
A <filename>.metadata.json is successfully uploaded next to it.
The PostgreSQL uploads table correctly records the JSONB metadata payload.
Manual Verification
Deploy the updated code, check Telegram bot responsiveness, and verify that:
Typing plain text commands correctly forwards user to upload/dashboard flows.
Files uploaded can be viewed inside /ATS ATLAS BOT/Files/... in Synology File Station along with their sidecar metadata files.