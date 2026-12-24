# How P-Pay turns a document into a cited chat answer

For the separate synthetic payment database, see the [RCA playground guide](rca/README.md).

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

**What leaves your machine?** Ingestion, embedding and database search run locally after the model files download. When Gemini requests search, the planner sends a catalog outline, short question and limited history to Gemini for planning. The answer call sends conversation history, the original question and up to eight retrieved passages with source labels. Use only documents suitable for that destination and for everyone with access to this shared knowledge base. The live chat tests also use the configured Gemini account.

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

### Generic query planning (REQ-031)

Run these commands from the backend folder with the virtual environment active.

```powershell
python ingest.py --metadata-only
python ingest.py
python retrieve.py --plan "tell me about 5 p-pay clients ?"
```

The first command fills missing catalogs from PostgreSQL without loading E5, changing vectors or moving files. The second also scans `docs/new` and archives successful files in `docs/embedded`. An unchanged file keeps its embeddings. Replacing a file under the same name regenerates its chunks, embeddings and catalog together if its fingerprint changes.

**How the catalog works**

[build_catalog](app/services/document_catalog.py) creates a local outline. The title comes from the filename, the summary is the opening 180 characters, and the topics come from frequent words. PDF pages use their opening lines with a common running header removed when possible. Markdown uses headings. The [repository](app/repositories/document_repository.py) stores the result in `documents.catalog` (JSONB). A section key such as `3:2` means document ID 3 and starting chunk index 2. The actual page number comes from the chunk metadata.

**How the planner works**

When Gemini requests a search, both chat routes call [QueryPlanner.plan](app/services/query_planner.py). It sends Gemini a compact outline of up to eight documents and eight sections per document, selected by word overlap, plus up to two recent messages and the first 800 characters of the question. The planner sees titles and short section labels, which can include excerpts from files other than the final cited sources. Use documents suitable for sharing with Gemini. This extra call adds cost and latency. The existing chat usage fields cover final generation only.

Here is a live CLI plan for "tell me about 5 p-pay clients ?". IDs and wording can vary.

```json
{"query":"p pay clients list records","keywords":["clients","records","retail","education","travel"],"intent":"list","count":5,"documents":["3"],"sections":["3:2","3:3","3:4","3:5"]}
```

Pydantic checks the JSON. The service drops unknown document and section keys. The output budget is 192 tokens. A timeout after eight seconds, a provider error or invalid output falls back to the original question. Explicit P-Pay IDs skip planning. Configure the planner via `GOOGLE_REWRITE_MODEL` and the answer model via `GOOGLE_MODEL`.

**How the plan affects retrieval**

```python
plan = await self.planner.plan(self.engine, question, history)
# E5 initialization and length checks omitted
return await retrieve(self.engine, self.encoder, plan.query, original=question, plan=plan)
```

[Retrieval](app/services/retrieval.py) embeds the search phrase and adds the planned keywords to text search. The SQL gives preferred documents one extra keyword point and selected section starts three. A selected section start is eligible even without literal word overlap. The final sort adds 0.002 for a preferred document and 0.006 for a selected section start to the RRF score of keyword candidates. The CLI shows raw RRF. Other documents remain eligible. Different PDF pages are preferred over duplicate windows. List requests can raise the usual five-chunk limit to eight. This is a bounded search and cannot guarantee complete enumeration of a large document.

The live search returned pages 3, 2, 4, 5 and 1 in that order. The separate streaming API test found five distinct names in the cited excerpts on pages 2 and 3. The answer model sees the original question and the chosen chunks, so it still knows to provide five names. A new Markdown file with an Engineering heading follows exactly the same code path as the PDF.

Use [test_query_planner.py](tests/test_query_planner.py) with `TEST_RETRIEVAL_DB=1` for local page coverage or `TEST_GEMINI_RAG=1` for the live streaming test. The live test consumes Gemini quota. The CLI alias `--rewrite` also enables planning. Omit both flags for local search only.

## 3. Hybrid retrieval finds candidate evidence (REQ-026 to REQ-028)

Run the three versions from the backend folder to compare rankings without calling Gemini.

```powershell
python retrieve.py --mode semantic "What is PP-UPI-008?"
python retrieve.py --mode keyword "What is PP-UPI-008?"
python retrieve.py "What is PP-UPI-008?"
```

[retrieval.py](app/services/retrieval.py) runs two searches concurrently. Each supplies up to 20 candidates for the default hybrid mode.

- **Semantic search** encodes the question with E5 and ranks compatible vectors using the pgvector cosine distance operator `<=>`. Smaller distances come first. The CLI reports one minus that distance as similarity.
- **Keyword search** uses PostgreSQL English full-text search. It normalizes word endings and rewards matches across more terms. For P-Pay identifiers it looks for whole codes, ignoring case. It prioritizes matching headings and repeated exact mentions.
- **Reciprocal rank fusion (RRF)** merges candidates by database chunk ID. A result at position r earns `1 / (60 + r)` from that list. An absent result contributes zero. The PP-UPI-008 definition ranked third semantically and first by keyword, earning `1/63 + 1/61 = 0.032266`. RRF scores describe rank agreement, not factual confidence.

For explicit IDs only chunks containing a requested ID qualify. Definitions outrank passing mentions, then RRF orders each group. An unknown ID alone produces no evidence. Ordinary questions can return weak matches. The best hits are candidates for Gemini, not automatically five citations.

## 4. Native Gemini function calling (REQ-032)

Gemini decides **whether** to search. The existing planner decides **how** to search once the backend accepts a request. The backend runs the code and retains control of PostgreSQL. No SQL, API credentials, vector values or callable Python objects go to Gemini.

### Start with the user message

[The controller](app/api/v1/controllers/chat_controller.py) receives a message and optional conversation ID. [ChatService.prepare_stream](app/services/chat_service.py) loads the conversation, strips stale source markers from earlier assistant text, saves the new user message and builds the model request. This happens for both endpoints. A direct answer still uses the conversation database.

[GeminiClient._build_config](app/integrations/llm/gemini_client.py) includes one native Google SDK function declaration on the first call. The following abbreviated code shows its contract.

```python
genai_types.FunctionDeclaration(
    name="search_documents",
    description="Search indexed P-Pay documents for evidence.",
    parameters_json_schema={
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
    },
)
```

The model can answer normally or return a typed function call. SDK automatic execution is disabled so ChatService can check arguments, show progress, run local retrieval and preserve citations. The choice comes from Gemini. No keyword classifier routes greetings.

### Direct answer

For `hello`, the live streaming test received "Hello! How can I help you with payment operations, UPI, gateways, or routing today?" It verified zero knowledge-base searches, no retrieval activity and empty citations. This path normally uses one Gemini request. The service streams text deltas and saves the finished response.

### Search and answer

For `tell me about 5 p-pay clients ?`, Gemini returned the following function call, shown as JSON for readability.

```json
{"name":"search_documents","args":{"query":"tell me about 5 p-pay clients ?"}}
```

1. [parse_search](app/integrations/llm/gemini_client.py) checks the function name and accepts one nonempty string argument up to 32,000 characters. Extra fields, multiple calls and calls on the final pass are rejected. The original model parts, including any thought signatures, stay in memory for the next Gemini request.
2. [ChatService._search_documents](app/services/chat_service.py) uses the original user text if either query contains a P-Pay ID. It passes recent conversation context and the search text to [KnowledgeBase.search](app/services/grounding.py). The planner, E5, PostgreSQL and RRF follow sections 2 and 3 above.
3. Grounding assigns labels S1, S2 and so on to this turn's hits. SearchResult builds a native FunctionResponse with the call ID and a list of labeled excerpts. The next request contains the original history, model call and function response in that order. The SDK sends the FunctionResponse part under the user role. No extra user message is written to the database.
4. The final Gemini call has no tools enabled. It can cite evidence or explain that evidence is missing. A normal search uses three model requests including the planner. Explicit IDs skip the planner. Usage shown in chat covers the answering request only.
5. [ChatService._stream_turn](app/services/chat_service.py) exposes one logical stream. Search activity appears only if Gemini requests the tool. Grounding validates split citation markers as text arrives. Only the finished answer and cited source snapshots are saved. The REST handler runs the same decision with generate instead of stream and returns one JSON response.

One live answer cited page 3 for Quill Orbit Learning, Lakeglass Music Lab, Blue Finch Campus and Trellis Byte Press, and page 4 for Skyloom Transit. Order, names and labels can vary. The test checks that five distinct names occur in cited excerpts. A source number identifies its position in the current search, independent of PDF page number.

### Reproduce both paths

Run these from the backend virtual environment. The live tests use Gemini quota, the indexed PostgreSQL documents and isolated in-memory chat history.

```powershell
$env:TEST_GEMINI_RAG = "1"
python -m pytest -q -s tests/test_grounding.py::test_live_hello tests/test_query_planner.py::test_live_five_clients
Remove-Item Env:TEST_GEMINI_RAG
```

The retrieval CLI directly exercises the search pipeline. Use the chat endpoints or the live tests to observe the model choosing whether to search.

## 5. Streaming and citations

For `POST /api/v1/chat/stream`, the browser receives one stream_started event. Search activity is conditional. The following frames are abbreviated for readability.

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
