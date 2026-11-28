#!/usr/bin/env python3
"""
Adds token-by-token streaming to the RAG chat (backend + frontend).

Run it from the project root (the folder that contains src/ and frontend/):

    python apply_streaming.py            # apply the changes
    python apply_streaming.py --check    # dry run: shows what would change, writes nothing

Safety:
  * If any expected piece of code is not found, NOTHING is written.
  * Every changed file gets a backup next to it: <file>.bak_stream
  * Running it twice is harmless (already-patched files are skipped).
"""

import pathlib
import re
import shutil
import sys

DRY = "--check" in sys.argv
ROOT = pathlib.Path(sys.argv[sys.argv.index("--root") + 1]) if "--root" in sys.argv else pathlib.Path(".")

PROVIDER = ROOT / "src/stores/llm/providers/OpenAIProvider.py"
CONTROLLER = ROOT / "src/controllers/NLPController.py"
ROUTES = ROOT / "src/routes/nlp.py"
API_TS = ROOT / "frontend/src/lib/api.ts"
CHAT_HOOK = ROOT / "frontend/src/hooks/chat.tsx"
CHAT_PAGE = ROOT / "frontend/src/pages/app/Chat.tsx"


# =====================================================================
# New code blocks
# =====================================================================

PROVIDER_METHOD = r'''    def generate_text_stream(
        self,
        prompt: str,
        chat_history: list = None,
        max_output_tokens: int = None,
        temperature: float = None
    ):
        """Yields the answer piece by piece (used by the streaming endpoint)."""

        if not self.client:
            raise RuntimeError("OpenAI client was not set")

        if not self.generation_model_id:
            raise RuntimeError("Generation model for OpenAI was not set")

        chat_history = list(chat_history) if chat_history else []

        max_output_tokens = (
            max_output_tokens
            if max_output_tokens is not None
            else self.default_generation_max_output_tokens
        )

        temperature = (
            temperature
            if temperature is not None
            else self.default_generation_temperature
        )

        chat_history.append(
            self.construct_prompt(
                prompt=prompt,
                role=OpenAIEnums.USER.value
            )
        )

        stream = self.client.chat.completions.create(
            model=self.generation_model_id,
            messages=chat_history,
            max_tokens=max_output_tokens,
            temperature=temperature,
            stream=True,
        )

        for chunk in stream:
            if not chunk.choices:
                continue
            piece = chunk.choices[0].delta.content
            if piece:
                yield piece

'''

CONTROLLER_METHOD = r'''    async def prepare_rag_answer(
        self,
        project: Project,
        query: str,
        limit: int = 10,
        file_id: str = None,
        db_client=None
    ):
        """
        Steps 1-3 of answer_rag_question (retrieve, expand neighbors, build the
        prompt) WITHOUT calling the LLM. Used by the streaming endpoint.
        Returns None when nothing was retrieved.
        """

        t_start = time.perf_counter()

        retrieved_documents = await self.search_vector_db_collection(
            project=project,
            text=query,
            limit=limit,
            file_id=file_id,
            db_client=db_client
        )

        if not retrieved_documents:
            return None

        t_search = time.perf_counter()

        retrieved_documents = await self.expand_neighbors(
            retrieved_documents=retrieved_documents,
            db_client=db_client,
        )

        system_prompt = self.template_parser.get(
            "rag",
            "system_prompt"
        )

        merged_texts = self.merge_consecutive_chunks(retrieved_documents)

        documents_prompts = "\n".join([
            self.template_parser.get(
                "rag",
                "document_prompt",
                {
                    "doc_num": idx + 1,
                    "chunk_text": self.generation_client.process_text(text),
                }
            )
            for idx, text in enumerate(merged_texts)
        ])

        footer_prompt = self.template_parser.get(
            "rag",
            "footer_prompt",
            {
                "query": query
            }
        )

        chat_history = [
            self.generation_client.construct_prompt(
                prompt=system_prompt,
                role=self.generation_client.enums.SYSTEM.value,
            )
        ]

        full_prompt = "\n\n".join([
            documents_prompts,
            footer_prompt
        ])

        sources = []
        seen_sources = set()

        for doc in retrieved_documents:

            metadata = getattr(doc, "metadata", None) or {}

            file_name = (
                metadata.get("original_filename")
                or metadata.get("source")
                or metadata.get("file_id")
                or metadata.get("filename")
            )

            page = metadata.get("page")

            if not file_name:
                continue

            source_key = (file_name, page)

            if source_key in seen_sources:
                continue

            seen_sources.add(source_key)

            sources.append({
                "file_name": file_name,
                "page": page
            })

        print(
            f"[TIME] stream-prepare search+rerank={t_search - t_start:.2f}s "
            f"total={time.perf_counter() - t_start:.2f}s | "
            f"chunks={len(merged_texts)} prompt_chars={len(full_prompt)}",
            flush=True,
        )

        return {
            "full_prompt": full_prompt,
            "chat_history": chat_history,
            "contexts": list(merged_texts),
            "sources": sources,
        }

'''

ROUTE_BLOCK = r'''

# ==========================================================================
# RAG answer, streamed (newline-delimited JSON: sources, token..., done)
# ==========================================================================

@nlp_router.post("/index/answer-stream/{project_id}")
async def answer_rag_stream(
    request: Request,
    project_id: int,
    search_request: SearchRequest,
):
    project_model = await ProjectModel.create_instance(db_client=request.app.db_client)
    project = await project_model.get_project_or_create_one(project_id=project_id)

    nlp_controller = NLPController(
        vectordb_client=request.app.vectordb_client,
        generation_client=request.app.generation_client,
        embedding_client=request.app.embedding_client,
        reranker_client=request.app.reranker_client,
        template_parser=request.app.template_parser,
    )

    try:
        prepared = await nlp_controller.prepare_rag_answer(
            project=project,
            query=search_request.text,
            limit=search_request.limit,
            file_id=search_request.file_id,
            db_client=request.app.db_client,
        )
    except Exception as e:
        logger.exception(f"Error in answer_rag_stream (retrieval): {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "signal": ResponseSignal.RAG_ANSWER_ERROR.value,
                "message": str(e),
            },
        )

    if not prepared:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"signal": ResponseSignal.RAG_ANSWER_ERROR.value},
        )

    generation_client = request.app.generation_client

    def line(payload: dict) -> str:
        return json.dumps(payload, ensure_ascii=False) + "\n"

    def stream():
        started = time.perf_counter()
        first_token = None

        yield line({"type": "sources", "sources": prepared["sources"]})

        try:
            for piece in generation_client.generate_text_stream(
                prompt=prepared["full_prompt"],
                chat_history=prepared["chat_history"],
            ):
                if first_token is None:
                    first_token = time.perf_counter() - started
                yield line({"type": "token", "text": piece})

            yield line({"type": "done"})

            print(
                f"[TIME] stream first_token={first_token if first_token is not None else -1:.2f}s "
                f"generate_total={time.perf_counter() - started:.2f}s",
                flush=True,
            )

        except Exception as e:
            logger.exception(f"Error in answer_rag_stream (generation): {e}")
            yield line({"type": "error", "message": str(e)})

    return StreamingResponse(
        stream(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
'''

API_TS_APPEND = r'''

// ---------------------------------------------------------------------------
// Streaming: a POST that reads a newline-delimited JSON stream (one JSON object
// per line) and hands every object to onEvent as soon as it arrives.
// ---------------------------------------------------------------------------

export interface StreamOptions {
  body: unknown;
  signal?: AbortSignal;
  onEvent: (event: any) => void;
}

export async function apiStream(path: string, { body, signal, onEvent }: StreamOptions): Promise<void> {
  const init: RequestInit = { method: "POST", signal, body: JSON.stringify(body) };

  let response = await rawFetch(path, init, true);

  // an expired access token is renewed once, silently (same as api())
  if (response.status === 401) {
    const error = await parseError(response.clone());

    if (["token_expired", "invalid_token", "missing_token"].includes(error.code) && (await refreshSession())) {
      response = await rawFetch(path, init, true);
    }

    if (response.status === 401) {
      session.clear();
      onSessionLost?.();
    }
  }

  if (!response.ok) throw await parseError(response);
  if (!response.body) throw new ApiError(0, "network_error", "Streaming is not supported by this browser.");

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const handleLine = (raw: string) => {
    const text = raw.trim();
    if (!text) return;

    let event: unknown;
    try {
      event = JSON.parse(text);
    } catch {
      return; // ignore a broken line
    }
    onEvent(event);
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });

    let newline = buffer.indexOf("\n");
    while (newline >= 0) {
      handleLine(buffer.slice(0, newline));
      buffer = buffer.slice(newline + 1);
      newline = buffer.indexOf("\n");
    }
  }

  handleLine(buffer + decoder.decode());
}
'''

CHAT_STREAM_BLOCK = r'''const msgId = uid();
        let acc = "";
        let streamSources: Source[] = [];
        let shown = false;

        const patchMessage = (fields: Partial<Message>) =>
          setSessions((prev) => prev.map((s) => s.id === chatId
            ? { ...s, messages: s.messages.map((m) => (m.id === msgId ? { ...m, ...fields } : m)) }
            : s));

        await apiStream(`/api/v1/nlp/index/answer-stream/${projectId}`, {
          body: { text: text + generalGuard, limit: 20, file_id: fileId },
          signal,
          onEvent: (event) => {
            if (event.type === "sources") {
              streamSources = event.sources ?? [];
            } else if (event.type === "token") {
              acc += event.text;
              if (!shown) {
                shown = true;
                setSessions((prev) => prev.map((s) => s.id === chatId
                  ? { ...s, messages: [...s.messages, { id: msgId, role: "assistant", content: cleanText(acc), sources: streamSources }] }
                  : s));
              } else {
                patchMessage({ content: cleanText(acc) });
              }
            } else if (event.type === "error") {
              throw new Error(event.message || "Streaming failed");
            }
          },
        });

        if (!shown) throw new ApiError(400, "rag_answer_error", "No answer");
        patchMessage({ seconds: Math.round((Date.now() - started) / 1000) });'''


# =====================================================================
# Patch functions (each returns the new text, or raises ValueError)
# =====================================================================

def patch_provider(s: str) -> str:
    if "generate_text_stream" in s:
        return s
    m = re.search(r"^    def embed_text\(", s, re.M)
    if not m:
        raise ValueError("could not find 'def embed_text(' in OpenAIProvider.py")
    return s[: m.start()] + PROVIDER_METHOD + s[m.start():]


def patch_controller(s: str) -> str:
    if "prepare_rag_answer" in s:
        return s
    m = re.search(r"^([ \t]*)async def answer_rag_question\(", s, re.M)
    if not m:
        raise ValueError("could not find 'async def answer_rag_question(' in NLPController.py")
    if m.group(1) != "    ":
        raise ValueError("answer_rag_question is not indented with 4 spaces as expected")
    for needle in ("import time", "Project"):
        if needle not in s:
            raise ValueError(f"NLPController.py does not contain '{needle}' (needed by the new method)")
    return s[: m.start()] + CONTROLLER_METHOD + s[m.start():]


def patch_routes(s: str) -> str:
    if "answer-stream" in s:
        return s
    if not re.search(r"^from fastapi\.responses import JSONResponse\s*$", s, re.M):
        raise ValueError("could not find 'from fastapi.responses import JSONResponse' in routes/nlp.py")
    if not re.search(r"^import asyncio\s*$", s, re.M):
        raise ValueError("could not find 'import asyncio' in routes/nlp.py")
    if "import time" not in s:
        raise ValueError("routes/nlp.py does not import time")

    s = re.sub(
        r"^from fastapi\.responses import JSONResponse\s*$",
        "from fastapi.responses import JSONResponse, StreamingResponse",
        s, count=1, flags=re.M,
    )
    if not re.search(r"^import json\s*$", s, re.M):
        s = re.sub(r"^import asyncio\s*$", "import asyncio\nimport json", s, count=1, flags=re.M)

    return s.rstrip("\n") + "\n" + ROUTE_BLOCK


def patch_api_ts(s: str) -> str:
    if "apiStream" in s:
        return s
    for needle in ("async function rawFetch", "async function parseError", "export function refreshSession"):
        if needle not in s:
            raise ValueError(f"api.ts does not contain '{needle}'")
    return s.rstrip("\n") + "\n" + API_TS_APPEND


def patch_chat_hook(s: str) -> str:
    if "apiStream" in s:
        return s

    old_import = 'import { api, ApiError } from "@/lib/api";'
    if old_import not in s:
        raise ValueError("could not find the '@/lib/api' import line in chat.tsx")
    s = s.replace(old_import, 'import { api, apiStream, ApiError } from "@/lib/api";', 1)

    start_marker = "const result = await api<any>(`/api/v1/nlp/index/answer/${projectId}`"
    start = s.find(start_marker)
    if start < 0:
        raise ValueError("could not find the RAG request (index/answer) in chat.tsx")

    src_idx = s.find("sources: result.sources", start)
    if src_idx < 0 or src_idx - start > 900:
        raise ValueError("could not find the end of the RAG request block in chat.tsx")

    end = s.find("\n", src_idx)
    if end < 0:
        raise ValueError("unexpected end of chat.tsx")

    return s[:start] + CHAT_STREAM_BLOCK + s[end:]


def patch_chat_page(s: str) -> str:
    new = '{loading && messages[messages.length - 1]?.role === "user" && <Thinking multimodal={mode === "multimodal"} />}'
    if new in s:
        return s
    old = '{loading && <Thinking multimodal={mode === "multimodal"} />}'
    if old not in s:
        raise ValueError("could not find the <Thinking /> line in Chat.tsx")
    return s.replace(old, new, 1)


PATCHES = [
    (PROVIDER, patch_provider),
    (CONTROLLER, patch_controller),
    (ROUTES, patch_routes),
    (API_TS, patch_api_ts),
    (CHAT_HOOK, patch_chat_hook),
    (CHAT_PAGE, patch_chat_page),
]


def main() -> int:
    results = []
    errors = []

    for path, fn in PATCHES:
        if not path.exists():
            errors.append(f"{path}: file not found (run this from the project root)")
            continue
        original = path.read_text(encoding="utf-8")
        try:
            updated = fn(original)
        except ValueError as e:
            errors.append(f"{path}: {e}")
            continue
        results.append((path, original, updated))

    if errors:
        print("NOTHING WAS CHANGED. Problems found:\n")
        for e in errors:
            print("  -", e)
        print("\nSend me this output and I will fix the script.")
        return 1

    for path, original, updated in results:
        if original == updated:
            print(f"  already patched : {path}")
            continue
        if DRY:
            print(f"  would patch     : {path}")
            continue
        shutil.copy2(path, str(path) + ".bak_stream")
        path.write_text(updated, encoding="utf-8")
        print(f"  patched         : {path}   (backup: {path.name}.bak_stream)")

    print("\nDry run only, nothing written." if DRY else "\nDone.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
