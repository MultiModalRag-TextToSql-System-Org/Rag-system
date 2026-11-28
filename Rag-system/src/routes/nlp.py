import asyncio
import json
from fastapi import (
    APIRouter, BackgroundTasks, HTTPException, Request, status,
)
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from routes.schemes.nlp import PushRequest, SearchRequest, RAGEvalRequest
from models.ProjectModel import ProjectModel
from models.ChunkModel import ChunkModel
from controllers import NLPController
from models import ResponseSignal
from tqdm.auto import tqdm
import logging
import time

from helpers.tracing import (
    trace_span,
    update_observation,
    push_score,
    push_scores,
    score_rag_faithfulness_task,
    ONLINE_RAGAS_ENABLED,
)

logger = logging.getLogger('uvicorn.error')

nlp_router = APIRouter(
    prefix="/api/v1/nlp",
    tags=["api_v1", "nlp"],
)


# ==========================================================================
# Schemas
# ==========================================================================

class RAGFeedbackRequest(BaseModel):
    trace_id: str
    rating: int = 1          # 1 = good, 0 = bad
    comment: str = ""


# ==========================================================================
# Indexing (unchanged)
# ==========================================================================

@nlp_router.post("/index/push/{project_id}")
async def index_project(request: Request, project_id: int, push_request: PushRequest):
    try:
        project_model = await ProjectModel.create_instance(db_client=request.app.db_client)
        chunk_model = await ChunkModel.create_instance(db_client=request.app.db_client)
        project = await project_model.get_project_or_create_one(project_id=project_id)

        if not project:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={"signal": ResponseSignal.PROJECT_NOT_FOUND_ERROR.value},
            )

        nlp_controller = NLPController(
            vectordb_client=request.app.vectordb_client,
            generation_client=request.app.generation_client,
            embedding_client=request.app.embedding_client,
            reranker_client=request.app.reranker_client,
            template_parser=request.app.template_parser,
        )

        has_records = True
        page_no = 1
        inserted_items_count = 0
        idx = 0

        collection_name = nlp_controller.create_collection_name(project_id=project.project_id)

        _ = await request.app.vectordb_client.create_collection(
            collection_name=collection_name,
            embedding_size=request.app.embedding_client.embedding_size,
            do_reset=push_request.do_reset,
        )

        try:
            total_chunks_count = await chunk_model.get_total_chunk_count(project_id=project.project_id)
        except Exception as e:
            logger.warning(f"[INDEX] Could not get chunk count (table may not be ready yet): {e}")
            total_chunks_count = 0

        pbar = tqdm(total=total_chunks_count, desc="Vector Indexing", position=0)

        while has_records:
            page_chunks = await chunk_model.get_project_chunks(project_id=project.project_id, page_no=page_no)
            if len(page_chunks):
                page_no += 1

            if not page_chunks or len(page_chunks) == 0:
                has_records = False
                break

            chunks_ids = [c.chunk_id for c in page_chunks]
            idx += len(page_chunks)

            is_inserted = await nlp_controller.index_into_vector_db(
                project=project,
                chunks=page_chunks,
                chunks_ids=chunks_ids,
            )

            if not is_inserted:
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content={"signal": ResponseSignal.INSERT_INTO_VECTORDB_ERROR.value},
                )

            pbar.update(len(page_chunks))
            inserted_items_count += len(page_chunks)

        return JSONResponse(content={
            "signal": ResponseSignal.INSERT_INTO_VECTORDB_SUCCESS.value,
            "inserted_items_count": inserted_items_count,
        })

    except asyncio.CancelledError:
        logger.info(f"Client disconnected. Cancelled indexing for project {project_id}.")
        return JSONResponse(status_code=499, content={"signal": "client_closed_request"})
    except Exception as e:
        logger.error(f"Error in index_project: {e}")
        return JSONResponse(status_code=500, content={"signal": "error", "message": str(e)})


@nlp_router.get("/index/info/{project_id}")
async def get_project_index_info(request: Request, project_id: int):
    project_model = await ProjectModel.create_instance(db_client=request.app.db_client)
    project = await project_model.get_project_or_create_one(project_id=project_id)

    nlp_controller = NLPController(
        vectordb_client=request.app.vectordb_client,
        generation_client=request.app.generation_client,
        embedding_client=request.app.embedding_client,
        reranker_client=request.app.reranker_client,
        template_parser=request.app.template_parser,
    )

    collection_info = await nlp_controller.get_vector_db_collection_info(project=project)

    return JSONResponse(content={
        "signal": ResponseSignal.VECTORDB_COLLECTION_RETRIEVED.value,
        "collection_info": collection_info,
    })


@nlp_router.post("/index/search/{project_id}")
async def search_index(request: Request, project_id: int, search_request: SearchRequest):
    project_model = await ProjectModel.create_instance(db_client=request.app.db_client)
    project = await project_model.get_project_or_create_one(project_id=project_id)

    nlp_controller = NLPController(
        vectordb_client=request.app.vectordb_client,
        generation_client=request.app.generation_client,
        embedding_client=request.app.embedding_client,
        reranker_client=request.app.reranker_client,
        template_parser=request.app.template_parser,
    )

    results = await nlp_controller.search_vector_db_collection(
        project=project,
        text=search_request.text,
        limit=search_request.limit,
    )

    if not results:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"signal": ResponseSignal.VECTORDB_SEARCH_ERROR.value},
        )

    return JSONResponse(content={
        "signal": ResponseSignal.VECTORDB_SEARCH_SUCCESS.value,
        "results": [result.dict() for result in results],
    })


# ==========================================================================
# RAG answer — traced + scored online
# ==========================================================================

@nlp_router.post("/index/answer/{project_id}")
async def answer_rag(
    request: Request,
    project_id: int,
    search_request: SearchRequest,
    background: BackgroundTasks,
):
    started = time.perf_counter()

    try:
        project_model = await ProjectModel.create_instance(db_client=request.app.db_client)
        project = await project_model.get_project_or_create_one(project_id=project_id)

        nlp_controller = NLPController(
            vectordb_client=request.app.vectordb_client,
            generation_client=request.app.generation_client,
            embedding_client=request.app.embedding_client,
            reranker_client=request.app.reranker_client,
            template_parser=request.app.template_parser,
        )

        trace_id = None
        answer = None
        full_prompt = None
        chat_history = None
        contexts = []
        sources = []

        with trace_span(
            name="rag.answer",
            input={"question": search_request.text},
            metadata={
                "project_id": str(project_id),
                "source": "api",
            },
        ) as (trace_id, observation):

            answer, full_prompt, chat_history, contexts, sources = (
                await nlp_controller.answer_rag_question(
                    db_client=request.app.db_client,
                    project=project,
                    query=search_request.text,
                    limit=search_request.limit,
                    return_contexts=True,
                    file_id=search_request.file_id,
                )
            )

            update_observation(
                observation,
                output={
                    "answer": answer,
                    "context_count": len(contexts or []),
                    "source_count": len(sources or []),
                },
            )

            elapsed = time.perf_counter() - started

            push_scores(
                trace_id,
                {
                    "latency_seconds": elapsed,
                    "answer_present": 1.0 if answer else 0.0,
                    "context_count": float(len(contexts or [])),
                    "source_count": float(len(sources or [])),
                },
                metadata={"source": "api"},
            )

            if ONLINE_RAGAS_ENABLED and answer and contexts:
                background.add_task(
                    score_rag_faithfulness_task,
                    trace_id,
                    search_request.text,
                    answer,
                    contexts,
                )

        if not answer:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={"signal": ResponseSignal.RAG_ANSWER_ERROR.value},
            )

        response = JSONResponse(content={
            "signal": ResponseSignal.RAG_ANSWER_SUCCESS.value,
            "answer": answer,
            "sources": sources,
            "full_prompt": full_prompt,
            "chat_history": chat_history,
        })
        if trace_id:
            response.headers["X-Langfuse-Trace-Id"] = trace_id
        return response

    except asyncio.CancelledError:
        logger.info(f"Client disconnected. Cancelled RAG generation for project {project_id}.")
        return JSONResponse(status_code=499, content={"signal": "client_closed_request"})

    except Exception as e:
        logger.exception(f"Error in answer_rag: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "signal": ResponseSignal.RAG_ANSWER_ERROR.value,
                "message": str(e),
            },
        )


# ==========================================================================
# User feedback (thumbs up / down) — the "user evaluations"
# ==========================================================================

@nlp_router.post("/feedback")
async def submit_rag_feedback(body: RAGFeedbackRequest):
    """Attach a user rating (1 = good, 0 = bad) to an existing trace."""
    ok = push_score(
        trace_id=body.trace_id,
        name="user_rating",
        value=body.rating,
        comment=body.comment,
        metadata={"source": "user"},
    )
    return {
        "success": ok,
        "trace_id": body.trace_id,
        "message": "Feedback recorded." if ok else "Could not record feedback.",
    }


# ==========================================================================
# Multimodal + evaluate endpoints (unchanged)
# ==========================================================================

@nlp_router.post("/index/multimodal-answer/{project_id}")
async def answer_multimodal_rag(
    request: Request,
    project_id: int,
    search_request: SearchRequest,
):
    total_start = time.perf_counter()

    project_model = await ProjectModel.create_instance(db_client=request.app.db_client)
    project = await project_model.get_project_or_create_one(project_id=project_id)

    nlp_controller = NLPController(
        vectordb_client=request.app.vectordb_client,
        generation_client=request.app.generation_client,
        embedding_client=request.app.embedding_client,
        reranker_client=request.app.reranker_client,
        template_parser=request.app.template_parser,
    )

    start = time.perf_counter()
    documents = await nlp_controller.prepare_multimodal_documents(
        project=project,
        query=search_request.text,
        limit=search_request.limit,
        db_client=request.app.db_client,
    )
    print(f"[TIME] prepare_multimodal_documents: {time.perf_counter() - start:.2f}s")

    start = time.perf_counter()
    analyzed_documents = await nlp_controller.analyze_multimodal_documents(
        documents=documents,
        query=search_request.text,
    )
    print(f"[TIME] analyze_multimodal_documents: {time.perf_counter() - start:.2f}s")

    start = time.perf_counter()
    answer = await nlp_controller.generate_multimodal_answer(
        documents=analyzed_documents,
        query=search_request.text,
    )
    print(f"[TIME] generate_multimodal_answer: {time.perf_counter() - start:.2f}s")

    for document in analyzed_documents:
        document.pop("image", None)

    print(f"[TIME] TOTAL: {time.perf_counter() - total_start:.2f}s")

    if not answer:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"signal": ResponseSignal.RAG_ANSWER_ERROR.value},
        )

    return {
        "query": search_request.text,
        "answer": answer,
        "documents": analyzed_documents,
    }


@nlp_router.post("/evaluate-rag/{project_id}")
async def evaluate_rag_general(request: Request, project_id: int, body: RAGEvalRequest):
    try:
        generation_client = request.app.generation_client
        contexts_text = "\n\n".join([f"[{i+1}] {c}" for i, c in enumerate(body.contexts)])

        prompt = f"""
أنت خبير تقييم.
بناءً على:
1. سؤال المستخدم: {body.question}
2. إجابة النظام: {body.answer}
3. النصوص المسترجعة: {contexts_text}

قم بتقييم حاجتين من 0 إلى 100:
أ) الأمانة (Faithfulness): هل إجابة النظام مستندة على النصوص؟ (100 = كل الكلام في النص، 0 = تأليف).
ب) الملاءمة (Relevance): هل النصوص المسترجعة تجيب على سؤال المستخدم؟

الرد بصيغة JSON فقط:
{{"faithfulness": 90, "relevance": 85, "reason": "سبب التقييم"}}
"""
        response = generation_client.generate_text(prompt=prompt, temperature=0.0)

        import json
        import re
        cleaned = response.replace("```json", "").replace("```", "").strip()
        match = re.search(r'\{.*\}', cleaned, re.DOTALL)
        if match:
            cleaned = match.group(0)

        parsed = json.loads(cleaned)
        return {
            "success": True,
            "faithfulness": parsed.get("faithfulness", 0),
            "relevance": parsed.get("relevance", 0),
            "reason": parsed.get("reason", ""),
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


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
