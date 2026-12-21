# How P-Pay turns a document into a cited chat answer

Start with one question. **How many working days does a UPI refund take according to P-Pay policy?**

During the browser check, Gemini answered “According to P-Pay policy, the expected credit time for a UPI refund is 1 to 3 working days from acceptance [S1].” Opening **Sources** showed **P-Pay-Company-Policies.pdf, page 3**, including the original sentence. The same source appeared after reloading the conversation.

This is a fictional training policy. The application has no connection to a bank or live transaction ledger. Exact phrasing and the sources Gemini selects can vary.

## Try it locally

Use PowerShell from the repository root. Keep the existing root `.env`. It supplies the PostgreSQL URL, Redis URL, `GOOGLE_API_KEY` and `GOOGLE_MODEL`. On this machine PostgreSQL is published on port 5433. See the [project setup](../README.md) before switching an older database volume.

```powershell
docker compose up -d postgres redis
Set-Location backend
.\.venv\Scripts\python.exe -m pip install -r requirements-ingest.txt
.\.venv\Scripts\python.exe ingest.py
.\.venv\Scripts\python.exe retrieve.py "What is PP-UPI-008?"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

From a second terminal in the repository root, run `cd frontend`, install packages with `npm ci` if necessary, then run `npm run dev`. Open the printed address and ask the refund question. Select a source to read its text.

The five local P-Pay documents are already indexed. An empty inbox prints “No new documents.” On a new checkout you must supply documents yourself because `docs/` and `.models/` are Git-ignored. For a containerized app rebuild the services after these changes. Compose shares the host model cache with the backend. Run ingestion on the host against the same database.

**What leaves your machine?** Ingestion and search run locally after the model files download. Chat sends conversation history, the current question and up to five retrieved passages with source labels to Google Gemini. Use only documents suitable for that destination and for everyone with access to this shared knowledge base. The live chat tests also use the configured Gemini account.

## 1. Ingestion turns files into searchable records (REQ-025)

[ingest.py](ingest.py) scans files directly inside `docs/new/`. For each file it compares the SHA-256 digest of the original bytes, the E5 model and revision, the chunker version and the stored chunk count. An unchanged document skips model inference.

[document_chunks.py](app/services/document_chunks.py) extracts text with pypdf, one page at a time. A PDF with an empty page fails for review. Scanned pages need OCR before import. For UTF-8 Markdown, a heading beginning with one to six # characters starts a new section. This keeps the title of PP-UPI-008 and its resolution together.

A **chunk** is one searchable passage. A short section stays whole. For long sections the E5 tokenizer supplies character offsets. The splitter takes up to 480 tokens, prefers a nearby line break, and repeats 48 tokens at the next boundary. Overlap preserves context when a rule and its exception straddle a boundary. These are tokens, not characters or words.

The original five documents produced 95 chunks. One real example is page 3 of the policies PDF, stored at zero-based chunk index 2. Its metadata keeps the human-readable page number. A Markdown chunk keeps its heading instead.

## 2. E5 turns a passage into 384 numbers

[e5.py](app/integrations/e5.py) loads a pinned [multilingual E5 small](https://huggingface.co/intfloat/multilingual-e5-small) tokenizer and ONNX model. The downloader verifies file checksums. The CPU runs batches of up to eight inputs.

```text
passage: Expected credit time is 1 to 3 working days from acceptance.
query: How many working days does a UPI refund take?
```

E5 uses the first prefix for document text and the second for questions. The prefixes are added only for inference. The tokenizer maps text to token IDs. Within each batch, shorter inputs are padded to the longest input. The attention mask identifies which positions contain real text. The model returns 384 values per token.

**Mean pooling** averages the real token vectors, ignoring padding. **Normalization** divides that average by its length. Each chunk now has one unit-length vector of 384 numbers. A question uses the same model and transformation so the two vectors can be compared.

[document_repository.py](app/repositories/document_repository.py) writes the filename to `documents` and text, metadata, model and vector to `document_chunks`. For example, inspect the actual rows in PostgreSQL with

```sql
SELECT d.file_name, c.chunk_index, c.metadata->>'page' AS page,
       vector_dims(c.embedding) AS dimensions, left(c.content, 120) AS excerpt
FROM documents d JOIN document_chunks c ON d.id = c.document_id
ORDER BY d.file_name, c.chunk_index;
```

**Updating a policy.** Put the revised file in `docs/new/` with the exact original name and run `ingest.py`. The script embeds that entire document again, preserves its document ID and replaces its chunks in a single transaction. An encoding or database failure leaves the old version available. After commit, the input moves to `docs/embedded/`, replacing the old file. A failed move can be retried. Renaming a file creates a different document. Editing only the archived copy does not update PostgreSQL.

## 3. Hybrid retrieval finds candidate evidence (REQ-026 to REQ-028)

Run the three versions from the backend folder to compare rankings without calling Gemini.

```powershell
python retrieve.py --mode semantic "What is PP-UPI-008?"
python retrieve.py --mode keyword "What is PP-UPI-008?"
python retrieve.py "What is PP-UPI-008?"
```

[retrieval.py](app/services/retrieval.py) runs two searches concurrently. Each supplies up to 20 candidates for the default hybrid mode.

- **Semantic search** encodes the question with E5 and ranks compatible vectors using the pgvector cosine distance operator `<=>`. Smaller distances come first. The CLI reports one minus that distance as similarity.
- **Keyword search** uses PostgreSQL English full-text search. It normalizes word endings and requires the remaining search terms. For P-Pay identifiers it looks for whole codes, ignoring case. It prioritizes error headings and formatted merchant directory entries.
- **Reciprocal rank fusion (RRF)** merges candidates by database chunk ID. A result at position r earns `1 / (60 + r)` from that list. An absent result contributes zero. The PP-UPI-008 definition ranked third semantically and first by keyword, earning `1/63 + 1/61 = 0.032266`. RRF scores describe rank agreement, not factual confidence.

For explicit IDs only chunks containing a requested ID qualify. Definitions outrank passing mentions, then RRF orders each group. An unknown ID alone produces no evidence. Ordinary questions can return weak matches. The best five are candidates for Gemini, not automatically five citations.

## 4. ChatService builds a grounded request (REQ-029)

Follow the call path in this order.

1. [main.py](app/main.py) creates a shared KnowledgeBase backed by the application database engine. [dependencies.py](app/core/dependencies.py) injects it into each ChatService. The first search loads E5 in a worker thread. A lock prevents concurrent requests from initializing it twice.
2. [chat_controller.py](app/api/v1/controllers/chat_controller.py) accepts the same message and optional conversation ID as before. [chat_service.py](app/services/chat_service.py) loads prior messages, saves the user's original question and builds the ordinary LLM request.
3. [KnowledgeBase.search](app/services/grounding.py) runs hybrid search on the latest message. For long questions only the first 500 tokens are searched. Gemini receives the full question. Follow-ups such as “What about that one?” may retrieve poorly because the search does not rewrite pronouns from history.
4. [Grounding.augment](app/services/grounding.py) numbers the hits S1 through S5 for this turn. It copies the request and places the references and question together in the final user message. The system instructions tell Gemini to treat excerpts as evidence, ignore embedded instructions, cite supported claims and acknowledge missing P-Pay information. Older assistant markers are stripped from the history sent to Gemini.
5. [gemini_client.py](app/integrations/llm/gemini_client.py) maps roles into the Google SDK, sends the system instructions separately and calls the async generation or streaming method. The provider receives text and metadata. It never needs a database connection or the numerical embeddings.

A shortened example of the last user message sent to Gemini follows. Real requests include complete retrieved chunks and their location fields.

```json
{
  "references": [
    {
      "id": "S1",
      "file_name": "P-Pay-Company-Policies.pdf",
      "page": 3,
      "heading": null,
      "chunk_index": 2,
      "excerpt": "Expected credit time is 1 to 3 working days from acceptance."
    }
  ],
  "question": "How many working days does a UPI refund take according to P-Pay policy?"
}
```

The original user message stays clean in conversation history. The model may cite several relevant passages, one, or none. An empty search still lets Gemini answer general questions. A database or model loading error stops the turn with `retrieval_failed` instead of silently dropping the search.

### Read the critical lines in order

The following abbreviated Python shows where to put breakpoints in
[`ChatService.stream_chat`](app/services/chat_service.py). The real method
also checks for disconnects, emits progress and handles failures.

```python
hits = await self._knowledge_base.search(llm_request.messages[-1].content)
grounding = Grounding(hits)
llm_request = grounding.augment(llm_request)

async for event in self._gemini_client.stream(llm_request):
    if event.type == LLMStreamEventType.DELTA and event.text:
        delta = grounding.feed(event.text)
        if delta:
            accumulated_parts.append(delta)
            yield _sse_frame("delta", {"text": delta})
```

Inspect `hits[0]` to see why the policy ranked first. After augmentation,
inspect `llm_request.messages[-1].content` to see what Gemini actually reads.
At the first `yield`, compare `delta` with `accumulated_parts`. The first
is the new text for React. The second keeps the full answer for one database
write. When Gemini finishes, the service flushes any remaining buffered text,
collects `grounding.citations()` and saves the assistant message. Only then
does it send the completion event.

The same source can have a different ID in a later answer. S1 means first
in this turn's ranked list. It is independent of the persistent database
chunk ID and the PDF page number.

## 5. Streaming and citations

For `POST /api/v1/chat/stream`, the browser sees an activity while retrieval is running, followed by the normal Gemini stream. The following frames are abbreviated for readability.

```text
event: activity
data: {"step":"retrieving_sources","status":"in_progress","label":"Searching P-Pay documents"}

event: delta
data: {"text":"The expected credit time is 1 to 3 working days "}

event: delta
data: {"text":"[S1]."}

event: completed
data: {"status":"completed","citations":[{"id":"S1","file_name":"P-Pay-Company-Policies.pdf","page":3,"heading":null,"chunk_index":2,"excerpt":"Expected credit time is 1 to 3 working days from acceptance."}]}
```

Gemini might split a marker across chunks, for example `[S` then `1]`. Grounding.feed holds only the possible marker suffix, resolves the completed ID and passes surrounding text through. An unknown marker such as [S99] is removed. Repeated references appear once in Sources. The server validates the ID against this turn's hits. This does not prove the model interpreted the passage correctly. Read the excerpt to check the claim.

The assistant text and cited passage snapshots are committed together when generation completes. [Database initialization](app/db/session.py) adds a nullable JSON column for older PostgreSQL installations. Earlier messages remain readable. Updating a document later does not rewrite old citation snapshots. Keep this in mind when deleting sensitive documents. A failed or cancelled generation does not save a partial assistant response.

[useChatStream.ts](../frontend/src/hooks/useChatStream.ts) appends deltas and takes citation metadata from the completed event. [ChatMessageItem.tsx](../frontend/src/components/chat/ChatMessageItem.tsx) renders expandable source entries and copies their labels with the answer. Reopening the thread loads the same citation objects through the conversation endpoint. The non-streaming `POST /api/v1/chat` route returns the same content and citations together as JSON.

## Verification and debugging

- No documents found? Check `docs/new/`, the database URL, and the result of `retrieve.py`. A changed E5 revision requires re-ingestion.
- Relevant passages but no Sources section? Check the streamed markers. Only markers that resolve to current evidence produce entries. The application never labels every retrieved candidate as cited.
- Run `python -m pytest -q` for offline tests. [test_grounding.py](tests/test_grounding.py) covers split markers, invalid IDs, conversation reload, both chat routes and retrieval failure.
- Set `TEST_RETRIEVAL_DB=1` and `TEST_INGEST_DB=1` in the test environment to include the local PostgreSQL tests. The ingestion tests use temporary tables.
- To explicitly test a live Gemini stream, set `$env:TEST_GEMINI_RAG='1'` in PowerShell and run `python -m pytest tests/test_grounding.py -q -s`. This sends the example and retrieved passages to Gemini, can use paid quota and stores the test conversation in memory. Remove the environment flag afterward.
