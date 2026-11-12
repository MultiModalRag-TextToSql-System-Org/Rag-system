"""
Text-to-SQL golden evaluation for the mini-rag project.

For every golden question the evaluator
  1. asks SQLController.query() (the real pipeline: LLM -> validator ->
     read-only execution),
  2. runs the question's gold_sql on the same database,
  3. compares the two RESULTS (execution accuracy). Different SQL that
     returns the same rows counts as correct.

No judge LLM is used: it is fast and free apart from the generation model.

THREE SEPARATE MODES (--mode):

  excel         Excel -> SQL tables -> questions. The "data analysis" flow:
                the Excel file is loaded into its own database and the
                golden questions are asked about it.        (default)
  ingest-check  Excel -> SQL ONLY: checks that every sheet was loaded
                correctly (row counts, sums, distinct values, nulls). No
                LLM, no questions.
  database      A database you CONNECT (no Excel, nothing is loaded or
                changed): golden questions about its tables.
                Needs --db and --questions.

Run from the src/ folder:

    PYTHONPATH=. python evaluation/sql_evaluator.py --ids S01,J03 --tag smoke
    PYTHONPATH=. python evaluation/sql_evaluator.py --tag full
    PYTHONPATH=. python evaluation/sql_evaluator.py --category arabic
    PYTHONPATH=. python evaluation/sql_evaluator.py --verify      # semantic check ON
    PYTHONPATH=. python evaluation/sql_evaluator.py --excel-name my.xlsx --questions my.json
    PYTHONPATH=. python evaluation/sql_evaluator.py --mode database --db sqlite:///assets/database/sql/ecommerce.db --questions db.json

RAGAS SQL metrics (optional, --ragas):

    PYTHONPATH=. python evaluation/sql_evaluator.py --ragas
    PYTHONPATH=. python evaluation/sql_evaluator.py --ragas --ragas-metrics datacompy,equivalence

    datacompy   : RAGAS DataCompyScore. Executes nothing new: compares the
                  predicted result table with the gold result table
                  (rows F1). No LLM. Needs: pip install datacompy
    equivalence : RAGAS LLMSQLEquivalence. A judge LLM (RAGAS_JUDGE_MODEL,
                  default gpt-4o-mini) says whether the predicted SQL and
                  the gold SQL mean the same. Slower, and a 7B judge
                  is not very reliable: use it as a second opinion only.

In excel / ingest-check mode the Excel file is NOT read from a datasets
folder. Upload it to the app first (POST /api/v1/data/upload/<project_id> or
the Upload File button), exactly like the PDF of the RAG evaluation. The
evaluator finds it by its original file name (--excel-name, or --file-id),
loads it into the project's Excel store (database_url excel://<project_id>)
and asks the questions. The database in .env, the connected databases and
the vector database are never touched.
"""

import argparse
import asyncio
import csv
import json
import os
import re
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from collections import Counter
from helpers.tracing import (
    trace_span,
    update_observation,
    push_score,
    push_scores,
    flush as langfuse_flush,
)
import itertools
EVAL_DIR = Path(__file__).resolve().parent
DEFAULT_QUESTIONS = EVAL_DIR / "datasets" / "sql_golden_questions.json"
DEFAULT_EXCEL_NAME = "sql_demo.xlsx"
RESULTS_DIR = EVAL_DIR / "results"

DEFAULT_PROJECT_ID = 1


# ==========================================================================
# Result comparison
# ==========================================================================

def _cell(value):
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return str(int(value))
    if isinstance(value, (int, float)):
        return f"{round(float(value), 2):.2f}"
    return str(value).strip()


def _col(rows, c):
    return [_cell(r.get(c)) for r in rows]


def _project(rows, cols):
    return [tuple(_cell(r.get(c)) for c in cols) for r in rows]


def strip_limit(sql):
    return re.sub(r"\s+LIMIT\s+\d+\s*;?\s*$", "", sql.strip().rstrip(";"), flags=re.I)


def is_topn(gold_sql):
    m = re.search(r"\bLIMIT\s+(\d+)\s*;?\s*$", gold_sql or "", re.I)
    return bool(m) and int(m.group(1)) >= 1


def _candidates(g, ref_rows, pred_cols, pred_rows, subset):
    gv = Counter(_col(ref_rows, g))
    out = []
    for p in sorted(pred_cols, key=lambda p: p != g):      # الاسم المتطابق الأول
        pv = Counter(_col(pred_rows, p))
        if (not (pv - gv)) if subset else (pv == gv):
            out.append(p)
    return out


def _assignments(cand_lists):
    for combo in itertools.product(*cand_lists):
        if len(set(combo)) == len(combo):                  # أعمدة predicted مختلفة
            yield combo


def same_result(gold, predicted, order_matters, gold_full=None):
    g_cols, p_cols = list(gold["columns"]), list(predicted["columns"])
    g_rows, p_rows = gold["rows"], predicted["rows"]

    if len(g_rows) != len(p_rows):
        return False
    if not g_rows:
        return True

    ref_rows = gold_full["rows"] if gold_full is not None else g_rows
    cands = [_candidates(g, ref_rows, p_cols, p_rows, gold_full is not None) for g in g_cols]
    if any(not c for c in cands):
        return False

    gold_t = _project(g_rows, g_cols)
    allowed = Counter(_project(ref_rows, g_cols)) if gold_full is not None else None

    for combo in _assignments(cands):                      # جرّب كل التوزيعات الممكنة
        pred_t = _project(p_rows, combo)
        if gold_full is not None:                          # Top-N: التعادل مقبول
            if any(t not in allowed for t in pred_t):
                continue
            i = len(g_cols) - 1                            # آخر عمود = الـ metric
            if sorted(t[i] for t in pred_t) == sorted(t[i] for t in gold_t):
                return True
        elif (gold_t == pred_t) if order_matters else (Counter(gold_t) == Counter(pred_t)):
            return True
    return False
# ==========================================================================
# Core loop (no project imports: easy to test)
# ==========================================================================

async def evaluate_questions(
    questions,
    ask,
    run_gold,
    max_rows=100,
    max_retries=2,
    dataset_tag="sql_golden",
):
    """
    Same as before, but each question gets its own Langfuse trace, and the
    evaluation scores are pushed to that trace. The trace id is stored in
    the record as `_langfuse_trace_id` (stripped before saving).
    """

    results = []

    for index, item in enumerate(questions, start=1):

        print(
            f"[{index}/{len(questions)}] {item['id']} | "
            f"{item['category']} | {item['question']}"
        )

        started = time.time()

        record = {
            "id": item["id"],
            "category": item["category"],
            "question": item["question"],
            "gold_sql": item.get("gold_sql"),
            "predicted_sql": None,
            "status": None,
            "attempts": None,
            "verified": None,
            "gold_rows": None,
            "predicted_rows": None,
            "error": "",
            "_langfuse_trace_id": None,
        }

        expect_error = bool(item.get("expect_error"))

        with trace_span(
            name="sql_eval.question",
            input={
                "question": item["question"],
                "id": item["id"],
                "category": item["category"],
            },
            metadata={
                "source": "sql_evaluator",
                "dataset_tag": dataset_tag,
                "question_id": str(item["id"]),
            },
        ) as (trace_id, observation):

            record["_langfuse_trace_id"] = trace_id

            try:
                response = await ask(item["question"], max_rows, max_retries)

                record["predicted_sql"] = response.get("sql")
                record["attempts"] = response.get("attempts")
                record["verified"] = response.get("verified")

                predicted = response["result"]
                record["predicted_rows"] = predicted.get("row_count")
                record["_pred"] = predicted
                record["_order"] = bool(item.get("order_matters"))

                if expect_error:
                    record["status"] = "unexpected_success"
                else:
                    gold = run_gold(item["gold_sql"])
                    gold_full = (
                        run_gold(strip_limit(item["gold_sql"]))
                        if is_topn(item["gold_sql"])
                        else None
                    )
                    record["gold_rows"] = len(gold["rows"])
                    record["_gold"] = gold

                    record["status"] = (
                        "correct"
                        if same_result(
                            gold,
                            predicted,
                            bool(item.get("order_matters")),
                            gold_full,
                        )
                        else "wrong_result"
                    )

            except Exception as exc:
                record["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
                record["status"] = (
                    "refused_ok" if expect_error else "sql_error"
                )

            record["seconds"] = round(time.time() - started, 1)

            print(
                f"    {record['status']} | attempts={record['attempts']} | "
                f"{record['seconds']}s | "
                f"{(record['predicted_sql'] or record['error'])[:110]}"
            )

            update_observation(
                observation,
                output={
                    "status": record["status"],
                    "predicted_sql": record["predicted_sql"],
                },
            )

            sent = push_scores(
                trace_id,
                {
                    "latency_seconds": record["seconds"],
                    "sql_validity": (
                        1.0 if record["status"] != "sql_error" else 0.0
                    ),
                    "sql_verified": (
                        None if record["verified"] is None
                        else (1.0 if record["verified"] else 0.0)
                    ),
                    "sql_attempts": float(record["attempts"] or 0),
                    "execution_correct": (
                        1.0 if record["status"] == "correct" else 0.0
                    ),
                    "execution_refused_ok": (
                        1.0 if record["status"] == "refused_ok" else 0.0
                    ),
                    "row_count": float(record["predicted_rows"] or 0),
                },
                metadata={"source": "sql_evaluator"},
            )
            if sent:
                print(f"    [Langfuse] {sent} scores sent → trace {str(trace_id)[:8]}...")

        results.append(record)

    return results


def summarize(results):
    good = {"correct", "refused_ok"}

    total = len(results)
    passed = sum(r["status"] in good for r in results)

    answerable = [
        r for r in results
        if r["status"] not in ("refused_ok", "unexpected_success")
    ]

    by_category = defaultdict(list)
    for r in results:
        by_category[r["category"]].append(r)

    lines = [
        "",
        "=" * 80,
        "TEXT-TO-SQL RESULTS",
        "=" * 80,
        f"Execution accuracy : {passed}/{total} = {passed / total:.1%}"
        if total else "No results",
    ]

    valid = [r for r in results if r["status"] != "sql_error"]
    lines.append(f"Valid SQL rate     : {len(valid)}/{total}")

    attempts = [r["attempts"] for r in results if r["attempts"]]
    if attempts:
        lines.append(f"Avg attempts       : {sum(attempts) / len(attempts):.2f}")

    lines.append(f"Avg seconds        : {sum(r['seconds'] for r in results) / total:.1f}")
    lines.append("")
    lines.append("Per category:")

    for category, rows in by_category.items():
        ok = sum(r["status"] in good for r in rows)
        lines.append(f"  {category:14} {ok}/{len(rows)}")

    failures = [r for r in results if r["status"] not in good]

    if failures:
        lines.append("")
        lines.append("Failures:")
        for r in failures:
            lines.append(f"  {r['id']} [{r['status']}] {r['question']}")
            lines.append(f"      predicted: {r['predicted_sql'] or r['error']}")
            if r["gold_sql"]:
                lines.append(f"      gold     : {r['gold_sql']}")

    return "\n".join(lines)


# ==========================================================================
# Excel -> SQL correctness (no LLM)
# ==========================================================================

def read_excel_source(excel_path):
    from openpyxl import load_workbook

    workbook = load_workbook(excel_path, data_only=True, read_only=True)
    sheets = {}

    for name in workbook.sheetnames:
        rows = workbook[name].iter_rows(values_only=True)
        headers = next(rows, None)

        if not headers:
            continue

        names, used = [], set()
        for header in headers:
            if header is None or not str(header).strip():
                names.append(None)
                continue
            base = str(header).strip()
            candidate, counter = base, 1
            while candidate.casefold() in used:
                counter += 1
                candidate = f"{base}_{counter}"
            used.add(candidate.casefold())
            names.append(candidate)

        columns = [n for n in names if n]
        if not columns:
            continue

        records = []
        for row in rows:
            record = {n: v for n, v in zip(names, row) if n}
            if any(v is not None for v in record.values()):
                records.append(record)

        sheets[name] = {"columns": columns, "rows": records}

    workbook.close()
    return sheets


def check_table(run_sql, table, columns, source_rows):
    q = lambda name: '"' + name.replace('"', '""') + '"'
    problems = []

    count = run_sql(f"SELECT COUNT(*) AS n FROM {q(table)}")["rows"][0]["n"]
    if count != len(source_rows):
        problems.append(f"row count: Excel {len(source_rows)} vs SQL {count}")

    for column in columns:
        name, original, sql_type = column["name"], column["original_name"], column["type"]
        values = [r.get(original) for r in source_rows]
        non_null = [v for v in values if v is not None]

        nulls = run_sql(
            f"SELECT COUNT(*) AS n FROM {q(table)} WHERE {q(name)} IS NULL"
        )["rows"][0]["n"]

        if nulls != len(values) - len(non_null):
            problems.append(
                f"{original}: empty cells Excel "
                f"{len(values) - len(non_null)} vs SQL {nulls}"
            )

        if sql_type in ("INTEGER", "BIGINT", "FLOAT") and non_null:
            total = run_sql(f"SELECT SUM({q(name)}) AS s FROM {q(table)}")["rows"][0]["s"]
            expected = sum(float(v) for v in non_null)
            if total is None or abs(float(total) - expected) > 1e-6 * max(1.0, abs(expected)):
                problems.append(f"{original}: SUM Excel {expected} vs SQL {total}")

        elif sql_type == "TEXT" and non_null:
            distinct = run_sql(
                f"SELECT COUNT(DISTINCT {q(name)}) AS d FROM {q(table)}"
            )["rows"][0]["d"]
            expected = len({str(v) for v in non_null})
            if distinct != expected:
                problems.append(
                    f"{original}: distinct values Excel {expected} vs SQL {distinct}"
                )

    return problems


async def run_ingest_check(args, file_id):
    from controllers.ExcelSQLController import ExcelSQLController
    from controllers.ProjectController import ProjectController

    with trace_span(
        name="sql_eval.ingest_check",
        input={
            "file_id": file_id,
            "project_id": args.project_id,
        },
        metadata={"source": "sql_evaluator_ingest"},
    ) as (trace_id, observation):

        summary = await ExcelSQLController(
            project_id=args.project_id
        ).ingest(file_id, if_exists="replace")

        uploaded_path = os.path.join(
            ProjectController().get_project_path(project_id=args.project_id),
            file_id,
        )

        source = read_excel_source(uploaded_path)

        run_gold, provider = build_gold_runner(f"excel://{args.project_id}")

        failures = 0

        print(
            f"Excel sheets: {len(source)} | "
            f"SQL tables created: {summary['tables_created']}"
        )

        if len(source) != summary["tables_created"]:
            failures += 1
            print("  !! sheet count does not match table count")

        try:
            for table in summary["tables"]:
                sheet = source.get(table["sheet_name"])

                if sheet is None:
                    failures += 1
                    print(f"  !! {table['sheet_name']}: not found in the Excel file")
                    continue

                problems = check_table(
                    run_gold,
                    table["table_name"],
                    table["columns"],
                    sheet["rows"],
                )

                types = ", ".join(
                    f"{c['name']}:{c['type']}" for c in table["columns"]
                )

                print(
                    f"{'PASS' if not problems else 'FAIL'} | "
                    f"{table['sheet_name']} -> {table['table_name']} "
                    f"| {len(sheet['rows'])} rows | {types}"
                )
                for problem in problems:
                    print(f"       - {problem}")

                failures += bool(problems)
        finally:
            provider.disconnect()

        push_scores(
            trace_id,
            {
                "ingest_failure_count": float(failures),
                "ingest_success": 1.0 if failures == 0 else 0.0,
                "ingest_sheets": float(len(source)),
                "ingest_tables": float(summary["tables_created"]),
            },
            metadata={"source": "sql_evaluator_ingest"},
        )

        update_observation(
            observation,
            output={
                "sheets": len(source),
                "tables": summary["tables_created"],
                "failures": failures,
            },
        )

        print(
            "\nExcel -> SQL check:",
            "ALL TABLES FAITHFUL" if not failures else f"{failures} problem(s)",
        )

        return failures


# ==========================================================================
# RAGAS SQL metrics
# ==========================================================================

def _csv_value(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, float):
        return round(value, 4)
    return value


def result_to_csv(columns, rows, sort_rows):
    import io
    body = [[_csv_value(row.get(c)) for c in columns] for row in rows]
    if sort_rows:
        body.sort(key=lambda r: [str(x) for x in r])
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(columns)
    writer.writerows(body)
    return buffer.getvalue()


def csv_pair(gold, predicted, order_matters):
    gold_columns = list(gold["columns"])
    predicted_columns = list(predicted["columns"])
    predicted_rows = predicted["rows"]

    if len(predicted_columns) == len(gold_columns):
        predicted_rows = [
            {g: row.get(p) for g, p in zip(gold_columns, predicted_columns)}
            for row in predicted_rows
        ]
        predicted_columns = gold_columns

    sort_rows = not order_matters

    return (
        result_to_csv(gold_columns, gold["rows"], sort_rows),
        result_to_csv(predicted_columns, predicted_rows, sort_rows),
    )


def strip_auto_limit(predicted_sql, gold_sql, max_rows):
    import re
    if not predicted_sql or "limit" in (gold_sql or "").lower():
        return predicted_sql
    return re.sub(
        rf"\s+LIMIT\s+{max_rows}\s*;?\s*$",
        "",
        predicted_sql.strip(),
        flags=re.IGNORECASE,
    )


def schema_text(schema):
    return "\n".join(
        f"CREATE TABLE {table} ("
        + ", ".join(f"{c['name']} {c['type']}" for c in info["columns"])
        + ");"
        for table, info in schema.items()
    )


def _scores(result, metric):
    frame = result.to_pandas()
    column = metric.name if metric.name in frame.columns else frame.columns[-1]
    return [None if v != v else float(v) for v in frame[column].tolist()]


def run_ragas_sql_metrics(results, wanted, schema, max_rows=100):
    from datasets import Dataset
    from ragas import evaluate
    from ragas.run_config import RunConfig

    for record in results:
        record["ragas_datacompy"] = None
        record["ragas_sql_equiv"] = None

    answered = [
        r for r in results
        if r["status"] in ("correct", "wrong_result") and "_gold" in r
    ]

    if not answered:
        print("RAGAS: no answered questions to score.")
        return

    run_config = RunConfig(timeout=7200, max_retries=2, max_workers=1)

    if "datacompy" in wanted:
        from ragas.metrics import DataCompyScore

        rows = []
        for r in answered:
            gold_csv, predicted_csv = csv_pair(r["_gold"], r["_pred"], r["_order"])
            rows.append({
                "user_input": r["question"],
                "response": predicted_csv,
                "reference": gold_csv,
            })

        metric = DataCompyScore()

        result = evaluate(
            dataset=Dataset.from_list(rows),
            metrics=[metric],
            run_config=run_config,
            raise_exceptions=False,
            show_progress=True,
        )

        for r, score in zip(answered, _scores(result, metric)):
            r["ragas_datacompy"] = score

    if "equivalence" in wanted:
        from ragas.llms import llm_factory
        from ragas.metrics import LLMSQLEquivalence

        import httpx
        from dotenv import load_dotenv
        load_dotenv()

        from openai import OpenAI

        # After removing ollama, default straight to OpenAI. If a custom
        # judge URL is configured (RAGAS_JUDGE_URL), honour it.
        client_kwargs = {
            "api_key": os.getenv("OPENAI_API_KEY"),
            "timeout": httpx.Timeout(3600.0, connect=10.0),
            "max_retries": 0,
        }
        judge_url = os.getenv("RAGAS_JUDGE_URL")
        if judge_url and judge_url.strip():
            client_kwargs["base_url"] = judge_url

        client = OpenAI(**client_kwargs)

        llm = llm_factory(
            model=os.getenv("RAGAS_JUDGE_MODEL", "gpt-4o-mini"),
            provider="openai",
            client=client,
            temperature=0.0,
        )

        rows = [
            {
                "user_input": r["question"],
                "response": strip_auto_limit(r["predicted_sql"], r["gold_sql"], max_rows),
                "reference": r["gold_sql"],
                "reference_contexts": [schema],
            }
            for r in answered
        ]

        metric = LLMSQLEquivalence(llm=llm)

        result = evaluate(
            dataset=Dataset.from_list(rows),
            metrics=[metric],
            llm=llm,
            run_config=run_config,
            raise_exceptions=False,
            show_progress=True,
        )

        for r, score in zip(answered, _scores(result, metric)):
            r["ragas_sql_equiv"] = score


def safe_run_ragas(results, wanted, schema, max_rows):
    try:
        run_ragas_sql_metrics(results, wanted, schema, max_rows)
    except ImportError as exc:
        print(
            f"\nRAGAS SQL metrics skipped: missing package ({exc}).\n"
            "  Try: pip install datacompy pandas  (and a ragas version that still "
            "exposes DataCompyScore / LLMSQLEquivalence in ragas.metrics)."
        )
    except Exception as exc:
        print(f"\nRAGAS SQL metrics failed: {type(exc).__name__}: {str(exc)[:300]}")
        print("  The execution-accuracy results below are still saved.")


def summarize_ragas(results):
    answerable = [r for r in results if r["category"] != "unanswerable"]
    lines = ["", "RAGAS SQL metrics:"]

    for key, label in (
        ("ragas_datacompy", "DataCompyScore (rows F1)"),
        ("ragas_sql_equiv", "LLMSQLEquivalence"),
    ):
        scored = [r[key] for r in answerable if r.get(key) is not None]
        if not scored and not any(key in r for r in results):
            continue
        if not scored:
            lines.append(f"  {label:26} no scores")
            continue
        with_failures = sum(scored) / len(answerable)
        lines.append(
            f"  {label:26} {sum(scored) / len(scored):.3f} on {len(scored)} answered"
            f" | {with_failures:.3f} over all {len(answerable)} answerable (failures = 0)"
        )

    return "\n".join(lines)


# ==========================================================================
# Project wiring
# ==========================================================================

def load_questions(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    for row in data:
        if not row.get("expect_error") and not row.get("gold_sql"):
            raise ValueError(f"{row.get('id')}: gold_sql is required.")
    return data


async def load_project_assets(project_id):
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.orm import sessionmaker

    from helpers.config import get_settings
    from models.AssetModel import AssetModel
    from models.enums.AssetTypeEnum import AssetTypeEnum

    settings = get_settings()

    engine = create_async_engine(
        f"postgresql+asyncpg://{settings.POSTGRES_USERNAME}:{settings.POSTGRES_PASSWORD}"
        f"@{settings.POSTGRES_HOST}:{settings.POSTGRES_PORT}/{settings.POSTGRES_MAIN_DATABASE}"
    )

    db_client = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    try:
        asset_model = await AssetModel.create_instance(db_client=db_client)
        assets = await asset_model.get_all_project_assets(
            asset_project_id=project_id,
            asset_type=AssetTypeEnum.FILE.value,
        )
        return [
            {
                "asset_name": a.asset_name,
                "original_filename": (a.asset_config or {}).get("original_filename") or a.asset_name,
            }
            for a in assets
        ]
    finally:
        await engine.dispose()


def _norm_name(name):
    return re.sub(r"[\s_]+", "-", (name or "").strip().lower())


def find_uploaded_excel(assets, project_id, name="", file_id=""):
    excel = [
        a for a in assets
        if a["original_filename"].lower().endswith((".xlsx", ".xlsm"))
    ]

    listing = "\n".join(
        f"    - {a['original_filename']}   (file_id: {a['asset_name']})" for a in excel
    ) or "    (none)"

    if file_id:
        found = [a for a in assets if a["asset_name"] == file_id]
    else:
        found = [a for a in excel if _norm_name(a["original_filename"]) == _norm_name(name)]

    if not found:
        raise RuntimeError(
            f"No uploaded Excel file named '{name or file_id}' in project {project_id}.\n"
            f"Upload it first (POST /api/v1/data/upload/{project_id}, or the Upload File "
            f"button), then run again. Uploaded Excel files:\n{listing}"
        )

    if len(found) > 1:
        raise RuntimeError(
            f"'{name}' was uploaded {len(found)} times in project {project_id}. "
            f"Pick one with --file-id:\n{listing}"
        )

    return found[0]


async def resolve_uploaded_excel(args):
    assets = await load_project_assets(args.project_id)
    return find_uploaded_excel(
        assets,
        args.project_id,
        name=args.excel_name,
        file_id=args.file_id,
    )


async def prepare_database(project_id, file_id):
    from controllers.ExcelSQLController import ExcelSQLController
    summary = await ExcelSQLController(project_id=project_id).ingest(
        file_id,
        if_exists="replace",
    )
    print(
        f"Loaded {summary['tables_created']} tables / "
        f"{summary['total_rows_inserted']} rows: "
        + ", ".join(t["table_name"] for t in summary["tables"])
    )


def build_sql_controller():
    from controllers.SQLController import SQLController
    from helpers.config import get_settings
    from stores.llm.LLMProviderFactory import LLMProviderFactory
    from stores.sql.templates import SQLTemplateParser

    settings = get_settings()

    generation_client = LLMProviderFactory(settings).create(
        provider=settings.GENERATION_BACKEND
    )
    generation_client.set_generation_model(
        model_id=settings.GENERATION_MODEL_ID
    )

    return SQLController(
        generation_client=generation_client,
        sql_template_parser=SQLTemplateParser(
            language=settings.PRIMARY_LANG,
            default_language=settings.DEFAULT_LANG,
        ),
    )


def build_gold_runner(database_url=None):
    from helpers.sql_access import resolve_sql_target
    from stores.sql.SQLEnums import SQLProviderEnum
    from stores.sql.SQLProviderFactory import SQLProviderFactory

    provider_name, url = resolve_sql_target(None, database_url)

    provider = SQLProviderFactory.create(
        provider=SQLProviderEnum(provider_name),
        database_url=url,
    )

    def run_gold(sql):
        return provider.execute(sql, max_rows=10000, read_only=True)

    return run_gold, provider


async def main(args):
    if args.mode == "database":
        if not args.db:
            raise SystemExit("--mode database needs --db (the URL of the database you connect).")

        os.environ["SQL_DATABASE_URL"] = args.db

        if args.db.startswith("conn://"):
            os.environ.pop("SQL_PROVIDER", None)
        elif args.db.startswith("sqlite"):
            os.environ["SQL_PROVIDER"] = "sqlite"
        elif args.db.startswith("postgresql"):
            os.environ["SQL_PROVIDER"] = "postgresql"

        source_url = args.db
    else:
        source_url = f"excel://{args.project_id}"

    os.environ["SQL_SEMANTIC_VERIFY"] = "true" if args.verify else "false"

    if args.ragas:
        unknown = {m.strip() for m in args.ragas_metrics.split(",") if m.strip()} - {"datacompy", "equivalence"}
        if unknown:
            raise SystemExit(f"Unknown --ragas-metrics: {sorted(unknown)} (use datacompy and/or equivalence)")

    uploaded = None
    if args.mode in ("excel", "ingest-check"):
        uploaded = await resolve_uploaded_excel(args)

    if args.mode == "ingest-check":
        print(f"EXCEL -> SQL CHECK | {uploaded['original_filename']} (project {args.project_id})")
        failures = await run_ingest_check(args, uploaded["asset_name"])
        langfuse_flush()
        raise SystemExit(1 if failures else 0)

    questions = load_questions(args.questions)

    if args.ids:
        wanted = {x.strip() for x in args.ids.split(",") if x.strip()}
        questions = [q for q in questions if q["id"] in wanted]

    if args.category:
        questions = [q for q in questions if q["category"] == args.category]

    if args.limit:
        questions = questions[:args.limit]

    if not questions:
        raise RuntimeError("No questions matched the filters.")

    print("=" * 80)
    print(f"TEXT-TO-SQL EVALUATION | tag={args.tag or 'golden'} | {len(questions)} questions")
    print(f"Mode     : {args.mode}")
    if args.mode == "database":
        print(f"Database : {args.db} (connected, read-only)")
    else:
        print(f"Excel    : {uploaded['original_filename']} (uploaded, project {args.project_id})  ->  store {source_url}")
    print(f"Verify   : {'on' if args.verify else 'off'}")
    print("=" * 80)

    if args.mode == "excel" and not args.no_ingest:
        await prepare_database(args.project_id, uploaded["asset_name"])

    controller = build_sql_controller()
    run_gold, gold_provider = build_gold_runner(source_url)

    async def ask(question, max_rows, max_retries):
        return await controller.query(
            provider=None,
            database_url=source_url,
            question=question,
            max_rows=max_rows,
            max_retries=max_retries,
        )

    try:
        results = await evaluate_questions(
            questions,
            ask=ask,
            run_gold=run_gold,
            max_rows=args.max_rows,
            max_retries=args.max_retries,
            dataset_tag=args.tag or "golden",
        )
    finally:
        gold_provider.disconnect()

    if args.ragas:
        wanted = {m.strip() for m in args.ragas_metrics.split(",") if m.strip()}

        schema = ""
        if "equivalence" in wanted:
            schema = schema_text(
                await controller.get_schema(provider=None, database_url=source_url)
            )

        safe_run_ragas(results, wanted, schema, args.max_rows)

        # Push RAGAS scores to the exact question traces
        for record in results:
            trace_id = record.get("_langfuse_trace_id")
            if not trace_id:
                continue
            for key in ("ragas_datacompy", "ragas_sql_equiv"):
                value = record.get(key)
                if value is not None:
                    push_score(
                        trace_id,
                        key,
                        value,
                        metadata={"source": "sql_evaluator"},
                    )

    print(summarize(results))

    if args.ragas:
        print(summarize_ragas(results))

    # raw result tables are only needed for scoring
    results = [
        {k: v for k, v in r.items() if not k.startswith("_")}
        for r in results
    ]

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    base = RESULTS_DIR / f"sql_{args.tag or 'golden'}_{datetime.now():%Y%m%d_%H%M%S}"

    with open(f"{base}.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    with open(f"{base}.csv", "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=list(dict.fromkeys(k for r in results for k in r)),
        )
        writer.writeheader()
        writer.writerows(results)

    print(f"\nSaved: {base}.csv\nSaved: {base}.json")

    langfuse_flush()


def parse_args():
    parser = argparse.ArgumentParser(description="Text-to-SQL golden evaluation.")
    parser.add_argument("--mode", choices=["excel", "ingest-check", "database"], default="excel",
                        help="excel: Excel -> SQL -> questions | ingest-check: only verify the "
                             "Excel -> SQL load | database: a connected database (needs --db).")
    parser.add_argument("--questions", default=str(DEFAULT_QUESTIONS))
    parser.add_argument("--excel-name", default=DEFAULT_EXCEL_NAME,
                        help="Original file name of the Excel file you UPLOADED to the project.")
    parser.add_argument("--file-id", default="",
                        help="Internal file id (asset_name) of the uploaded Excel file, if the name is ambiguous.")
    parser.add_argument("--db", default="",
                        help="--mode database only: URL of the connected database.")
    parser.add_argument("--no-ingest", action="store_true",
                        help="Do not reload the Excel file.")
    parser.add_argument("--project-id", type=int, default=DEFAULT_PROJECT_ID)
    parser.add_argument("--ids", default="")
    parser.add_argument("--category", default="")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--tag", default="")
    parser.add_argument("--max-rows", type=int, default=10000)
    parser.add_argument("--max-retries", type=int, default=2)
    parser.add_argument("--ragas", action="store_true",
                        help="Also score with RAGAS SQL metrics.")
    parser.add_argument("--ragas-metrics", default="datacompy",
                        help="datacompy and/or equivalence (comma separated).")
    parser.add_argument("--verify", action="store_true",
                        help="Turn the semantic verifier on (extra LLM call per query).")
    return parser.parse_args()


if __name__ == "__main__":
    asyncio.run(main(parse_args()))