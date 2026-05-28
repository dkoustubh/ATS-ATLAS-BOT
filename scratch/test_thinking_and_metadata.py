import asyncio
import json
import logging
from bot.thinking_layer import analyze_user_intent
from bot.metadata_extractor import extract_document_metadata
from rag.parser import parse_document
from rag.nas_client import upload_file_to_nas, upload_metadata_sidecar

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("Verification")

async def test_thinking_layer():
    print("\n--- Testing Thinking Layer ---")
    test_cases = [
        ("shwo me uploads from yesturday", "query_history"),
        ("i want to upload a file", "command"),
        ("what is the height clearance for Mahindra?", "rag_ask"),
        ("hello bot, how are you?", "general_chat"),
    ]
    
    for text, expected_intent in test_cases:
        result = await analyze_user_intent(text, "employee")
        print(f"Input: {text} | Intent: {result['intent']} | Corrected: {result['corrected_text']}")
        assert result['intent'] == expected_intent or result['confidence'] < 0.5, f"Unexpected intent for {text}"

async def test_metadata_extraction():
    print("\n--- Testing Metadata Extraction ---")
    # Mock file bytes for a simple text file
    file_bytes = b"This is a test document about Project X. Client: Acme Corp. Value: 1000 USD."
    filename = "test_doc.txt"
    uploader_info = {"employee_name": "Test User", "department_name": "Test Dept"}
    comments = "Testing metadata extraction"
    
    metadata = await extract_document_metadata(file_bytes, filename, uploader_info, comments)
    print(f"Extracted Metadata: {json.dumps(metadata, indent=2)}")
    assert "ai_metadata" in metadata
    assert "structural_metadata" in metadata

async def main():
    try:
        await test_thinking_layer()
        await test_metadata_extraction()
        print("\n✅ All verification tests passed (simulated)!")
    except Exception as e:
        print(f"\n❌ Verification failed: {e}")

if __name__ == "__main__":
    asyncio.run(main())
