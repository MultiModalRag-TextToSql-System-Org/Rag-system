"""
Shared Langfuse tracing + scoring helpers.

Every score from the offline evaluators and the online API routes goes
through this module, so all of them end up with the same naming convention
and can be filtered together in Langfuse (`metadata.source`).

Naming convention:
    ragas_*      -> RAGAS metrics (offline or online)
    execution_*  -> execution-based metrics (SQL evaluator)
    user_*       -> explicit user feedback (thumbs up/down)
    (plain)      -> API-level metrics: latency, context_count, answer_present,
                    sql_attempts, row_count, ...

`metadata.source` values used here:
    "api"                  -> real user request (routes/nlp.py, routes/sql.py)
    "ragas_online"         -> RAGAS computed in background from an API request
    "sql_evaluator"        -> evaluation/sql_evaluator.py
    "sql_evaluator_ingest" -> evaluation/sql_evaluator.py --mode ingest-check
    "user"                 -> explicit user feedback
"""

from contextlib import contextmanager
import math
import os
import threading
from typing import Any, Dict, Optional
from dotenv import load_dotenv
load_dotenv()

# Only one thread flushes at a time
_FLUSH_LOCK = threading.Lock()


# ==========================================================================
# Safe Langfuse client (lazy import: the app still starts if langfuse is
# not installed or the backend is down)
# ==========================================================================

def get_langfuse_safe():
    try:
        from langfuse import get_client
        return get_client()
    except Exception as exc:
        print(f"[tracing] Langfuse unavailable: {type(exc).__name__}: {exc}")
        return None


# ==========================================================================
# Tracing
# ==========================================================================

@contextmanager
def trace_span(
    name: str,
    input: Any = None,
    metadata: Optional[Dict[str, Any]] = None,
):
    """
    Yield (trace_id, observation) for the span.

    If Langfuse is unavailable, yields (None, None) and never raises, so
    the caller keeps working.
    """
    langfuse = get_langfuse_safe()
    if langfuse is None:
        yield None, None
        return

    try:
        ctx = langfuse.start_as_current_observation(
            as_type="span",
            name=name,
            input=input,
            metadata=metadata or {},
        )
    except Exception as exc:
        print(f"[tracing] start span failed: {exc}")
        yield None, None
        return

    with ctx as observation:
        try:
            trace_id = langfuse.get_current_trace_id()
        except Exception:
            trace_id = None

        yield trace_id, observation


def update_observation(observation, **fields):
    """Safe observation.update(...) — does nothing if observation is None."""
    if observation is None:
        return
    try:
        observation.update(**fields)
    except Exception as exc:
        print(f"[tracing] observation update failed: {exc}")


# ==========================================================================
# Scores
# ==========================================================================

def _coerce(value) -> Optional[float]:
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def push_score(
    trace_id: Optional[str],
    name: str,
    value: Any,
    comment: str = "",
    metadata: Optional[Dict[str, Any]] = None,
) -> bool:
    """Push one numeric score. Returns True on success."""
    if not trace_id:
        return False

    score = _coerce(value)
    if score is None:
        return False

    langfuse = get_langfuse_safe()
    if langfuse is None:
        return False

    try:
        langfuse.create_score(
            trace_id=trace_id,
            name=name,
            value=score,
            data_type="NUMERIC",
            comment=comment,
            metadata=metadata or {},
        )
        return True
    except Exception as exc:
        print(f"[tracing] score '{name}' failed: {exc}")
        return False


def push_scores(
    trace_id: Optional[str],
    scores: Dict[str, Any],
    comment: str = "",
    metadata: Optional[Dict[str, Any]] = None,
) -> int:
    """Push several numeric scores. Returns the number actually sent."""
    sent = 0
    for name, value in (scores or {}).items():
        if push_score(trace_id, name, value, comment=comment, metadata=metadata):
            sent += 1
    return sent


def flush() -> None:
    langfuse = get_langfuse_safe()
    if langfuse is None:
        return
    with _FLUSH_LOCK:
        try:
            langfuse.flush()
        except Exception as exc:
            print(f"[tracing] flush failed: {exc}")


# ==========================================================================
# Optional online RAGAS Faithfulness (no reference needed)
# ==========================================================================

ONLINE_RAGAS_ENABLED = (
    os.getenv("RAGAS_ONLINE_ENABLED", "false").lower()
    in ("1", "true", "yes", "on")
)


def online_rag_faithfulness(
    question: str,
    answer: str,
    contexts,
    judge_model: Optional[str] = None,
) -> Optional[float]:
    """
    Run RAGAS Faithfulness on ONE example. Returns a float in [0,1] or None.

    Faithfulness checks whether the answer is grounded in the retrieved
    contexts, so it does NOT need a ground-truth reference. Safe to run
    on real user questions.

    One judge LLM call — call from a FastAPI BackgroundTask.
    """
    if not answer or not contexts:
        return None

    try:
        from datasets import Dataset
        from ragas import evaluate
        from ragas.llms import llm_factory
        from ragas.metrics import Faithfulness
        from ragas.run_config import RunConfig

        import httpx
        from openai import OpenAI

        model = judge_model or os.getenv(
            "RAGAS_JUDGE_MODEL", "gpt-4o-mini"
        )
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            print("[tracing] online_rag_faithfulness: OPENAI_API_KEY is not set")
            return None

        client_kwargs = {
            "api_key": api_key,
            "timeout": httpx.Timeout(300.0, connect=10.0),
            "max_retries": 1,
        }
        judge_url = os.getenv("RAGAS_JUDGE_URL")
        if judge_url and judge_url.strip():
            client_kwargs["base_url"] = judge_url

        client = OpenAI(**client_kwargs)

        llm = llm_factory(
            model=model,
            provider="openai",
            client=client,
            temperature=0.0,
            max_tokens=2048,
        )

        dataset = Dataset.from_list([{
            "user_input": question,
            "response": answer,
            "retrieved_contexts": [str(c) for c in contexts],
        }])

        result = evaluate(
            dataset=dataset,
            metrics=[Faithfulness(llm=llm)],
            llm=llm,
            run_config=RunConfig(
                timeout=300, max_retries=1, max_workers=1
            ),
            raise_exceptions=False,
            show_progress=False,
        )

        df = result.to_pandas()
        if "faithfulness" not in df.columns:
            return None
        value = df["faithfulness"].iloc[0]
        if value != value:  # NaN
            return None
        return float(value)
    except Exception as exc:
        print(
            f"[tracing] online_rag_faithfulness failed: "
            f"{type(exc).__name__}: {exc}"
        )
        return None


def score_rag_faithfulness_task(
    trace_id: Optional[str],
    question: str,
    answer: str,
    contexts,
) -> None:
    """Background task wrapper: compute Faithfulness and push it."""
    if not trace_id:
        return
    faithfulness = online_rag_faithfulness(question, answer, contexts)
    if faithfulness is not None:
        push_score(
            trace_id,
            "ragas_faithfulness",
            faithfulness,
            comment="RAGAS Faithfulness (online, no reference)",
            metadata={"source": "ragas_online"},
        )