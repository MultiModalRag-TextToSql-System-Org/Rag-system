import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from controllers.SQLController import SQLController
from controllers.ExcelSQLController import ExcelSQLController
from routes.schemes.sql import (
    ExcelSQLIngestRequest,
    SQLSchemaRequest,
    SQLExecuteRequest,
    SQLQueryRequest,
    SQLEvalRequest,
)

from helpers.tracing import (
    trace_span,
    update_observation,
    push_score,
    push_scores,
)


sql_router = APIRouter(
    prefix="/sql",
    tags=["SQL"],
)


def get_sql_controller(request: Request):
    return SQLController(
        generation_client=request.app.generation_client,
        sql_template_parser=request.app.sql_template_parser,
    )


class SQLFeedbackRequest(BaseModel):
    trace_id: str
    rating: int = 1
    comment: str = ""


# ==========================================================================
# Schema / Tables / Execute / Generate
# ==========================================================================

@sql_router.post("/schema")
async def get_schema(request: Request, sql_request: SQLSchemaRequest):
    try:
        controller = get_sql_controller(request)
        schema = await controller.get_schema(
            provider=sql_request.provider,
            database_url=sql_request.database_url,
            tables=sql_request.tables,
        )
        return {"success": True, "schema": schema}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@sql_router.post("/tables")
async def get_tables(request: Request, sql_request: SQLSchemaRequest):
    try:
        controller = get_sql_controller(request)
        tables = await controller.get_tables(
            provider=sql_request.provider,
            database_url=sql_request.database_url,
        )
        return {"success": True, "tables": tables}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@sql_router.post("/execute")
async def execute(request: Request, sql_request: SQLExecuteRequest):
    try:
        controller = get_sql_controller(request)
        result = await controller.execute(
            provider=sql_request.provider,
            database_url=sql_request.database_url,
            query=sql_request.query,
            max_rows=sql_request.max_rows,
        )
        return {"success": True, "result": result}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@sql_router.post("/generate")
async def generate_sql(request: Request, sql_request: SQLQueryRequest):
    try:
        controller = get_sql_controller(request)
        result = await controller.generate_sql(
            provider=sql_request.provider,
            database_url=sql_request.database_url,
            question=sql_request.question,
            max_rows=sql_request.max_rows,
        )
        return {"success": True, "result": result}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


# ==========================================================================
# NL → SQL → validate → execute — traced + scored online
# ==========================================================================

@sql_router.post("/query")
async def query_sql(request: Request, sql_request: SQLQueryRequest):
    started = time.perf_counter()
    trace_id = None

    with trace_span(
        name="sql.query",
        input={"question": sql_request.question},
        metadata={
            "source": "api",
            "provider": sql_request.provider or "",
            "database_url": (sql_request.database_url or "")[:120],
        },
    ) as (trace_id, observation):

        try:
            controller = get_sql_controller(request)

            result = await controller.query(
                provider=sql_request.provider,
                database_url=sql_request.database_url,
                question=sql_request.question,
                max_rows=sql_request.max_rows,
                max_retries=sql_request.max_retries,
            )

            elapsed = time.perf_counter() - started
            row_count = (result.get("result") or {}).get("row_count", 0)
            verified = result.get("verified")

            update_observation(
                observation,
                output={
                    "sql": result.get("sql"),
                    "row_count": row_count,
                    "verified": verified,
                },
            )

            push_scores(
                trace_id,
                {
                    "latency_seconds": elapsed,
                    "sql_validity": 1.0 if result.get("sql") else 0.0,
                    "sql_execution_success": 1.0 if result.get("result") else 0.0,
                    "sql_verified": (
                        None if verified is None
                        else (1.0 if verified else 0.0)
                    ),
                    "sql_attempts": float(result.get("attempts", 0)),
                    "sql_error_count": float(len(result.get("errors", []))),
                    "row_count": float(row_count or 0),
                },
                metadata={"source": "api"},
            )

            response = JSONResponse(content={
                "success": True,
                "result": result,
            })
            if trace_id:
                response.headers["X-Langfuse-Trace-Id"] = trace_id
            return response

        except HTTPException:
            elapsed = time.perf_counter() - started
            push_scores(
                trace_id,
                {
                    "latency_seconds": elapsed,
                    "sql_validity": 0.0,
                    "sql_execution_success": 0.0,
                    "sql_error_count": 1.0,
                },
                metadata={"source": "api"},
            )
            update_observation(observation, level="ERROR")
            raise

        except Exception as e:
            elapsed = time.perf_counter() - started
            push_scores(
                trace_id,
                {
                    "latency_seconds": elapsed,
                    "sql_validity": 0.0,
                    "sql_execution_success": 0.0,
                    "sql_error_count": 1.0,
                },
                metadata={"source": "api"},
            )
            update_observation(
                observation,
                level="ERROR",
                status_message=str(e)[:500],
            )
            raise HTTPException(status_code=400, detail=str(e))


# ==========================================================================
# Excel → SQL ingest — traced + scored
# ==========================================================================

@sql_router.post("/ingest")
async def ingest_excel(request: ExcelSQLIngestRequest):
    started = time.perf_counter()
    trace_id = None

    with trace_span(
        name="sql.ingest_excel",
        input={
            "file_id": request.file_id,
            "project_id": request.project_id,
        },
        metadata={
            "source": "api",
            "if_exists": request.if_exists,
        },
    ) as (trace_id, observation):

        try:
            controller = ExcelSQLController(
                project_id=request.project_id,
                provider=request.provider.value if request.provider else None,
                database_url=request.database_url,
            )

            result = await controller.ingest(
                file_id=request.file_id,
                if_exists=request.if_exists,
            )

            elapsed = time.perf_counter() - started

            update_observation(
                observation,
                output={
                    "tables_created": result.get("tables_created"),
                    "total_rows_inserted": result.get("total_rows_inserted"),
                },
            )

            push_scores(
                trace_id,
                {
                    "latency_seconds": elapsed,
                    "ingest_success": 1.0,
                    "ingest_tables": float(result.get("tables_created", 0)),
                    "ingest_rows": float(result.get("total_rows_inserted", 0)),
                },
                metadata={"source": "api"},
            )

            response = JSONResponse(content={
                "success": True,
                "result": result,
            })
            if trace_id:
                response.headers["X-Langfuse-Trace-Id"] = trace_id
            return response

        except Exception as e:
            elapsed = time.perf_counter() - started

            push_scores(
                trace_id,
                {
                    "latency_seconds": elapsed,
                    "ingest_success": 0.0,
                },
                metadata={"source": "api"},
            )
            update_observation(
                observation,
                level="ERROR",
                status_message=str(e)[:500],
            )
            raise HTTPException(status_code=400, detail=str(e))


# ==========================================================================
# User feedback (thumbs up / down) — "user evaluations"
# ==========================================================================

@sql_router.post("/feedback")
async def submit_sql_feedback(body: SQLFeedbackRequest):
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
# LLM judge endpoint (unchanged)
# ==========================================================================

@sql_router.post("/evaluate")
async def evaluate_sql(request: Request, body: SQLEvalRequest):
    try:
        generation_client = request.app.generation_client
        prompt = f"""
                أنت خبير SQL. قيّم جودة الاستعلام التالي من 0 إلى 100.
                السؤال: {body.question}
                الاستعلام: {body.sql_query}
                النتيجة: {body.result_data}

                هل الاستعلام صحيح ومنطقي ويجيب على السؤال؟
                الرد JSON فقط: {{"score": 95, "reason": "السبب"}}
                """
        response = generation_client.generate_text(prompt=prompt, temperature=0.0)

        import json, re
        cleaned = response.replace("```json", "").replace("```", "").strip()
        match = re.search(r'\{.*\}', cleaned, re.DOTALL)
        if match:
            cleaned = match.group(0)
        parsed = json.loads(cleaned)
        return {
            "success": True,
            "score": parsed.get("score", 0),
            "reason": parsed.get("reason", ""),
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))