from pathlib import Path
from typing import Optional, Union
from app.rag.vector_store import search_hybrid
from app.llm import ask_llm


def generate_qa_prompt(
    context: str,
    question: str,
    repo_map_text: Optional[str] = None,
    relationships_text: Optional[str] = None,
) -> str:
    """
    Constructs a strict grounding prompt for CodeSage.
    When repo_map_text and/or relationships_text are provided (for architectural queries),
    includes high-level structural and static call-graph context while ensuring retrieved
    code snippets remain the primary source of truth.
    """
    has_map = bool(repo_map_text and repo_map_text.strip())
    has_rels = bool(relationships_text and relationships_text.strip())

    if has_map or has_rels:
        sections = []
        if has_map:
            sections.append(f"REPOSITORY STRUCTURE OVERVIEW:\n{repo_map_text.strip()}")
        if has_rels:
            sections.append(f"STATIC CALL & MODULE RELATIONSHIPS:\n{relationships_text.strip()}")
        overview_block = "\n\n".join(sections)

        rel_instruction = (
            "\n   Treat static call relationships as statically resolved references, not guaranteed runtime execution traces. "
            "Do not present ambiguous, external, or unresolved counts as confirmed calls."
            if has_rels
            else ""
        )

        return f"""You are CodeSage, an expert AI codebase intelligence and debugging assistant.

Answer the user's question using the provided CODE CONTEXT and REPOSITORY STRUCTURE OVERVIEW below.

STRICT INSTRUCTIONS:
1. Ground technical claims and implementation details in the RETRIEVED CODE CONTEXT snippets. Retrieved code snippets serve as the primary source of truth.
2. Use the REPOSITORY STRUCTURE OVERVIEW to understand high-level architectural component organization, file locations, and cross-module interactions.{rel_instruction}
3. Mention exact file names and line numbers when referencing functions, classes, or variables.
4. If the provided context does not contain sufficient information to answer the question accurately, explicitly state:
   "The available codebase context does not contain enough information to answer this question."
5. DO NOT hallucinate or fabricate file names, functions, classes, or code that is not supported by the context.
6. Provide clear, concise, and structured explanations suitable for technical architecture walkthroughs.

{overview_block}

RETRIEVED CODE CONTEXT:
{context}

USER QUESTION:
{question}

ANSWER:
"""

    return f"""You are CodeSage, an expert AI codebase intelligence and debugging assistant.

Answer the user's question using ONLY the provided CODE CONTEXT below.

STRICT INSTRUCTIONS:
1. Ground every statement in the code snippets provided.
2. Mention the exact file names and line numbers when referencing functions, classes, or variables.
3. If the provided context does not contain sufficient information to answer the question accurately, explicitly state:
   "The available codebase context does not contain enough information to answer this question."
4. DO NOT hallucinate or fabricate file names, functions, classes, or code that is not in the context.
5. Provide clear, concise, and structured explanations suitable for technical discussions and code walkthroughs.

CODE CONTEXT:
{context}

USER QUESTION:
{question}

ANSWER:
"""


MAX_CONTEXT_CHARS = 8000


def _build_bounded_context(results: list, max_chars: int = MAX_CONTEXT_CHARS) -> str:
    """
    Formats retrieved chunks in ranked order within a character budget so prompts
    stay comfortably inside Ollama's 4096-token context window.
    Preserves whole chunks rather than cutting mid-function whenever possible.
    """
    context_parts = []
    used_chars = 0

    for result in results:
        metadata = result["metadata"]
        file_path = metadata.get("file_path", "")
        start_line = metadata.get("start_line", 1)
        end_line = metadata.get("end_line", 1)
        symbol_name = metadata.get("name", "")
        symbol_type = metadata.get("type", "")
        content = result.get("content", "")

        block = (
            f"File: {file_path}\n"
            f"Symbol: {symbol_name} ({symbol_type})\n"
            f"Lines: {start_line}-{end_line}\n"
            f"Code:\n{content}\n"
            f"--------------------"
        )

        if used_chars + len(block) <= max_chars:
            context_parts.append(block)
            used_chars += len(block)
        elif not context_parts:
            # Ensure at least the top-ranked chunk is included using a line boundary
            header = (
                f"File: {file_path}\n"
                f"Symbol: {symbol_name} ({symbol_type})\n"
                f"Lines: {start_line}-{end_line}\n"
                f"Code:\n"
            )
            footer = "\n# ... (truncated for context budget)\n--------------------"
            avail = max(200, max_chars - len(header) - len(footer))
            snippet = content[:avail]
            last_nl = snippet.rfind("\n")
            if last_nl > avail // 2:
                snippet = snippet[:last_nl]
            context_parts.append(header + snippet + footer)
            used_chars = len(context_parts[0])
        else:
            # Skip oversized lower-ranked chunk to avoid cutting mid-function
            continue

    return "\n".join(context_parts)


def answer_codebase_question(
    question: str,
    repo_id: Optional[str] = None,
    return_sources: bool = False,
    storage_dir: Optional[Union[str, Path]] = None,
    max_context_chars: int = MAX_CONTEXT_CHARS,
):
    """
    Retrieves relevant code chunks using Hybrid Search (Vector + BM25 via RRF),
    builds grounded context, and answers the question with LLM.
    Uses intent-aware context sizing (5 chunks for single-symbol, 7 for architectural).
    For architectural queries, also loads and injects the compact repository map overview.
    """
    from app.rag.intent import classify_query_intent, ARCHITECTURAL
    detected_intent = classify_query_intent(question)
    target_n = 7 if detected_intent == ARCHITECTURAL else 5

    results = search_hybrid(
        question,
        repo_id=repo_id,
        n_results=target_n,
        intent=detected_intent
    )

    if not results:
        no_ctx_msg = "I couldn't find relevant code in the indexed repository."
        if return_sources:
            return {"answer": no_ctx_msg, "sources": []}
        return no_ctx_msg

    sources = []

    for result in results:
        metadata = result["metadata"]
        sources.append({
            "file_path": metadata.get("file_path", ""),
            "name": metadata.get("name", ""),
            "type": metadata.get("type", ""),
            "start_line": metadata.get("start_line", 1),
            "end_line": metadata.get("end_line", 1),
            "rrf_score": round(result.get("rrf_score", 0.0), 5),
            "matched_by": result.get("matched_by", [])
        })

    context = _build_bounded_context(results, max_chars=max_context_chars)

    # For architectural queries, load the saved repository map and static relationships
    repo_map_text = None
    relationships_text = None
    if detected_intent == ARCHITECTURAL and repo_id and str(repo_id).strip():
        try:
            from app.rag.repo_map import (
                load_repository_map,
                generate_compact_file_map_text,
                generate_compact_relationships_text,
            )
            saved_map = load_repository_map(repo_id=repo_id, storage_dir=storage_dir)
            if saved_map:
                repo_map_text = generate_compact_file_map_text(saved_map, max_tokens=250)
                relationships_text = generate_compact_relationships_text(saved_map, max_tokens=200)
        except Exception:
            repo_map_text = None
            relationships_text = None

    prompt = generate_qa_prompt(
        context,
        question,
        repo_map_text=repo_map_text,
        relationships_text=relationships_text,
    )

    try:
        answer = ask_llm(prompt)
    except Exception as e:
        answer = f"Error communicating with local LLM (Ollama): {str(e)}"

    if return_sources:
        return {
            "answer": answer,
            "sources": sources
        }

    return answer
