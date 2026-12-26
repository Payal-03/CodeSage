# CodeSage: AI-Powered Codebase Intelligence & Debugging Assistant

CodeSage is a local-first codebase intelligence and debugging assistant. It ingests GitHub repositories, extracts Abstract Syntax Tree (AST) symbols and static call graphs with Tree-Sitter, indexes code with hybrid semantic and lexical retrieval, persists repository architecture maps, and answers questions or investigates bugs using a locally hosted Ollama LLM.

---

## System Architecture

```mermaid
flowchart TD
    subgraph Ingestion ["1. Ingestion & Static Analysis"]
        GH["GitHub Repository"] --> FL["File Loader (file_loader.py)"]
        FL --> TS["Tree-Sitter AST Parser (code_parser.py)"]
        FL --> CE["Call & Import Extractor (call_extractor.py)"]
        TS --> CK["Symbol-Aware Chunker (chunker.py)"]
        CE --> CG["Cross-Module Call Graph (call_graph.py)"]
        TS & CG --> RM["Repository Map Builder (repo_map.py)"]
    end

    subgraph Storage ["2. Deterministic Local Storage"]
        CK --> ST["Sentence Transformers (all-MiniLM-L6-v2)"]
        ST --> CDB[("ChromaDB (chroma_db/)")]
        CK --> BM["BM25 Okapi Index"]
        RM --> RMJSON[("JSON Sidecars (repo_maps/)")]
    end

    subgraph Retrieval ["3. Intent-Aware Hybrid Retrieval & RRF"]
        Query["Developer Query / Bug Report"] --> INT["Intent Classifier (intent.py)"]
        INT --> VR["Dense Vector Search"]
        INT --> LR["Sparse Lexical Search (BM25)"]
        CDB --> VR
        BM --> LR
        VR & LR --> RRF["Reciprocal Rank Fusion"]
    end

    subgraph Generation ["4. Grounded Reasoning & UI"]
        RRF --> CTX["Bounded Context Assembler (qa.py)"]
        RMJSON --> CTX
        CTX --> OLLAMA["Ollama (qwen2.5:3b, num_predict=512)"]
        OLLAMA --> API["FastAPI REST API (:8000)"]
        RMJSON --> API
        API --> REACT["React + Vite Frontend (:5173)"]
        API --> STUI["Streamlit Frontend (:8501)"]
    end
```

---

## Key Features

1. **Tree-Sitter AST Parsing & Static Call Graph Analysis**
   - Extracts Python functions, async functions, classes, methods, decorators, imports (including relative and aliased), and module-level variables without fragile regexes.
   - Tracks lexical scopes and resolves cross-module calls (`resolved`, `ambiguous`, `external`, `unresolved`) strictly from static source evidence.
   - Persists deterministic per-repository file maps and confirmed relationship summaries as JSON sidecars in `<CodeSage root>/repo_maps/`.

2. **Intent-Aware Hybrid Retrieval with RRF**
   - Combines **Dense Vector Search** (`all-MiniLM-L6-v2` in ChromaDB) and **BM25 Okapi** lexical search with code-aware identifier tokenization.
   - Classifies queries (`ARCHITECTURAL`, `SINGLE_SYMBOL`, `DEBUGGING`) so architectural and code-flow questions also receive compact repository-map and static call-graph context while keeping retrieved code snippets as primary evidence.

3. **Bounded Local LLM Generation**
   - Runs locally against **Ollama (`qwen2.5:3b`)** with **\$0 API cost** and configurable `OLLAMA_NUM_PREDICT` (default: `512` tokens) and `MAX_CONTEXT_CHARS` (`8000` chars) to prevent timeouts inside Ollama's `4,096`-token context window.

4. **React Frontend with Interactive Architecture Explorer** (`frontend-react/`)
   - Editorial scrapbook-inspired developer workspace built with React, Vite, Tailwind CSS, React Router, and React Flow (`@xyflow/react`).
   - **Workspace**: Scan GitHub repositories, view real file/chunk counts, inspect indexed files, and switch between session repositories with strict `repo_id` isolation.
   - **Chat**: Repo-scoped conversation history, Markdown rendering, syntax-highlighted code blocks with copy buttons, and expandable source citations (file path, line range, symbol, RRF score).
   - **Architecture Explorer**: Powered by `GET /repository/architecture?repo_id=...` with:
     - Directory-grouped **Module View** with connected/unconnected indicators and confirmed dependency edges.
     - **Module-First Function Overview** (clean module cards that expand to show functions + caller/callee neighbor modules rather than overcrowding the canvas).
     - **Focused Function View** (adaptive Caller → Focused Function → Callee layout).
     - Function search with quick-focus dropdown, smooth zoom/pan controls, two-finger trackpad panning, pinch/Ctrl+scroll zoom, Fit to View, and browser Fullscreen API (`Esc` to exit).
   - **Bug Investigation**: Separates retrieved code evidence (`affected_files` + `sources`) from the structured 4-section AI diagnosis (`Root Cause Diagnosis`, `Affected Code`, `Suggested Fix`, `Verification`).
   - The legacy Streamlit frontend (`frontend/streamlit_app.py`) remains preserved and functional.

---

## API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Backend health check |
| `POST` | `/ask` | Direct LLM chat (non-RAG) |
| `POST` | `/repository/scan` | Clones, parses, builds call graph, indexes chunks in ChromaDB, and persists `repo_map` JSON |
| `GET` | `/repository/architecture?repo_id=<id>` | Read-only persisted architecture graph (`module_nodes`, `function_nodes`, `module_edges`, `call_edges`, `unresolved_summary`); requires explicit `repo_id` |
| `POST` | `/repository/ask` | Intent-aware RAG Q&A with source citations |
| `POST` | `/repository/investigate-bug` | Read-only bug investigation returning retrieved evidence and concise 4-section diagnosis |

---

## Configuration

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `OLLAMA_URL` | `http://127.0.0.1:11434/api/generate` | Local Ollama generation endpoint |
| `OLLAMA_MODEL` | `qwen2.5:3b` | Ollama model name |
| `OLLAMA_NUM_PREDICT` | `512` | Max generated output tokens per request (invalid values fall back to `512`) |
| `VITE_API_BASE_URL` | `/api` | React API base URL (proxied in Vite dev mode to `http://127.0.0.1:8000`) |

---

## Technology Stack

| Component | Technology | Role |
| :--- | :--- | :--- |
| **Backend** | FastAPI + Uvicorn | REST API for ingestion, architecture, Q&A, and debugging |
| **LLM** | Ollama (`qwen2.5:3b`) | Local inference |
| **Embeddings** | Sentence Transformers (`all-MiniLM-L6-v2`) | Dense semantic vectors |
| **Vector DB** | ChromaDB (`<root>/chroma_db/`) | Persistent repository-isolated vector storage |
| **Lexical Search** | `rank-bm25` (BM25Okapi) | Exact identifier & keyword search |
| **Parser / Analysis** | Tree-Sitter | AST parsing, call extraction, and cross-module call graph resolution |
| **Frontend (React)** | React, Vite, Tailwind CSS, React Router, `@xyflow/react` | Primary web workspace and interactive architecture explorer |
| **Frontend (Legacy)** | Streamlit | Preserved standalone interface |

---

## Setup & Installation

### Prerequisites
- **Python 3.10+**
- **Node.js 18+** and **npm** (for the React frontend)
- **Ollama** installed and running with `qwen2.5:3b`:
  ```bash
  ollama pull qwen2.5:3b
  ```

### Install Dependencies
```powershell
# Backend virtual environment
backend\venv\Scripts\activate
pip install -r backend/requirements.txt

# React frontend
npm --prefix frontend-react install
```

---

## Running CodeSage (PowerShell)

### 1. Start the FastAPI Backend (`:8000`)
```powershell
$env:PYTHONPATH="backend"
backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```
- Health check: `http://127.0.0.1:8000/health`
- Interactive API docs: `http://127.0.0.1:8000/docs`

### 2. Start the React Frontend (`:5173`)
```powershell
npm --prefix frontend-react run dev
```
- Open: `http://localhost:5173`

### 3. (Optional) Start the Legacy Streamlit Frontend (`:8501`)
```powershell
$env:PYTHONPATH="backend"
backend\venv\Scripts\streamlit.exe run frontend/streamlit_app.py --server.port 8501
```

---

## Testing & Verification

```powershell
# Run full isolated backend test suite (149 tests)
$env:PYTHONPATH="backend"
backend\venv\Scripts\python.exe -m unittest discover -s backend/tests -p "test_*.py"

# Build React frontend for production
npm --prefix frontend-react run build
```

- Automated tests isolate ChromaDB and `repo_maps/` into temporary directories so real repository collections are never overwritten.
- The 7-query retrieval evaluation benchmark (`backend/tests/test_retrieval_eval.py`) runs against explicit `repo_id="https://github.com/Payal-03/CodeSage"` (latest suite result: **149/149 passed**, Hit@5: **100.0% (7/7)**, MRR: `0.381`).

---

## Storage Paths

Both stores resolve deterministically relative to the repository root (independent of current working directory):
- ChromaDB collections: `<CodeSage root>/chroma_db/`
- Persisted repository maps & call-graph summaries: `<CodeSage root>/repo_maps/`

---

## Design Decisions & Grounding

- **AST-aligned chunking over fixed character splits**: Preserves whole functions, class methods, decorators, and imports for accurate retrieval and line citations.
- **Hybrid BM25 + Dense Vector RRF**: Captures both conceptual phrasing and exact code identifiers without manual score-weight tuning.
- **Static call-graph honesty**: Only statically resolved cross-module calls are shown as confirmed edges; ambiguous, external, and unresolved calls are tracked separately as counts and never presented as guaranteed runtime traces.
- **Strict grounding**: Q&A and Bug Investigation prompts instruct the LLM to cite exact retrieved files/lines and refuse to fabricate missing code.
