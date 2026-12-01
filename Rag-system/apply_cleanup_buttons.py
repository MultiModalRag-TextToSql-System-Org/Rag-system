#!/usr/bin/env python3
"""
1) "مسح المستندات" button: deletes every uploaded DOCUMENT (PDF / images / text) with its
   chunks and vectors, and KEEPS Excel files + the Excel database, SQL files and saved
   database connections.
2) "حذف المحدد" button: stops showing a file as deleted when the server failed to delete it.
3) Database connections: the API returns `connection_id` but the frontend reads `id`, so the
   trash button and the chat database picker could not tell connections apart. The API now
   returns both, the trash button asks for confirmation and shows errors.

Run from the project root (the folder that contains src/ and frontend/):

    python apply_cleanup_buttons.py --check     # dry run
    python apply_cleanup_buttons.py             # apply (backups: <file>.bak_clean)

If any expected code is not found, NOTHING is changed.
"""

import pathlib
import re
import shutil
import sys

DRY = "--check" in sys.argv
ROOT = pathlib.Path(sys.argv[sys.argv.index("--root") + 1]) if "--root" in sys.argv else pathlib.Path(".")

DATA_PY = ROOT / "src/routes/data.py"
DATABASES_PY = ROOT / "src/routes/databases.py"
DATA_HOOK = ROOT / "frontend/src/hooks/data.tsx"
DATA_PAGE = ROOT / "frontend/src/pages/app/Data.tsx"
DATABASES_PAGE = ROOT / "frontend/src/pages/app/Databases.tsx"


# =====================================================================
# New code
# =====================================================================

CLEAR_ENDPOINT = r'''


# =========================================================
# CLEAR DOCUMENTS
# Deletes the uploaded documents (PDF / images / text) with their chunks and vectors.
# KEEPS: Excel files (+ their chunks), the Excel database (assets/database/excel),
#        SQL files (assets/database/sql) and the saved database connections.
# =========================================================

KEEP_EXTENSIONS = (".xlsx", ".xls")


@data_router.delete("/clear-documents/{project_id}")
async def clear_documents_keep_excel(request: Request, project_id: int):
    errors = []
    deleted_files = []
    kept_files = []
    deleted_chunks = 0
    orphans_removed = 0

    nlp_controller = NLPController(
        vectordb_client=request.app.vectordb_client,
        generation_client=request.app.generation_client,
        embedding_client=request.app.embedding_client,
        reranker_client=request.app.reranker_client,
        template_parser=request.app.template_parser,
    )
    collection_name = nlp_controller.create_collection_name(project_id=project_id)
    project_path = ProjectController().get_project_path(project_id=project_id)

    to_delete = []

    # ---------- database: vectors -> chunks -> assets, in ONE transaction ----------
    try:
        async with request.app.db_client() as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT asset_id, asset_name FROM assets "
                        "WHERE asset_project_id = :pid AND asset_type = :atype"
                    ),
                    {"pid": project_id, "atype": AssetTypeEnum.FILE.value},
                )
            ).fetchall()

            for asset_id, asset_name in rows:
                if str(asset_name).lower().endswith(KEEP_EXTENSIONS):
                    kept_files.append(asset_name)
                else:
                    to_delete.append((asset_id, asset_name))

            if to_delete:
                asset_ids = [a for a, _ in to_delete]

                deleted_chunks = (
                    await session.execute(
                        text("SELECT COUNT(*) FROM chunks WHERE chunk_asset_id IN :ids")
                        .bindparams(bindparam("ids", expanding=True)),
                        {"ids": asset_ids},
                    )
                ).scalar() or 0

                table_exists = (
                    await session.execute(
                        text("SELECT to_regclass(:name) IS NOT NULL"),
                        {"name": collection_name},
                    )
                ).scalar()

                if table_exists and deleted_chunks:
                    await session.execute(
                        text(
                            f"DELETE FROM {collection_name} WHERE chunk_id IN "
                            "(SELECT chunk_id FROM chunks WHERE chunk_asset_id IN :ids)"
                        ).bindparams(bindparam("ids", expanding=True)),
                        {"ids": asset_ids},
                    )

                await session.execute(
                    text("DELETE FROM chunks WHERE chunk_asset_id IN :ids")
                    .bindparams(bindparam("ids", expanding=True)),
                    {"ids": asset_ids},
                )

                await session.execute(
                    text("DELETE FROM assets WHERE asset_id IN :ids")
                    .bindparams(bindparam("ids", expanding=True)),
                    {"ids": asset_ids},
                )

            await session.commit()

    except Exception as e:
        logger.exception(f"[CLEAR DOCUMENTS] database step failed: {e}")
        return JSONResponse(content={
            "success": False,
            "deleted_files": [],
            "kept_files": kept_files,
            "deleted_chunks": 0,
            "orphan_files_removed": 0,
            "errors": [f"db: {e}"],
        })

    # ---------- disk: only after the database step succeeded ----------
    for _, name in to_delete:
        file_path = os.path.join(project_path, name)
        try:
            if os.path.isfile(file_path):
                os.remove(file_path)
            deleted_files.append(name)
        except Exception as e:
            errors.append(f"{name}: {e}")

    # leftovers that no asset row points to (from older partial deletes); Excel files stay
    try:
        if os.path.isdir(project_path):
            for name in os.listdir(project_path):
                file_path = os.path.join(project_path, name)
                if os.path.isfile(file_path) and not name.lower().endswith(KEEP_EXTENSIONS):
                    os.remove(file_path)
                    orphans_removed += 1
    except Exception as e:
        errors.append(f"orphans: {e}")

    return JSONResponse(content={
        "success": len(errors) == 0,
        "deleted_files": deleted_files,
        "kept_files": kept_files,
        "deleted_chunks": deleted_chunks,
        "orphan_files_removed": orphans_removed,
        "errors": errors,
    })
'''

DATABASES_HELPER = r'''


def _with_id(connection):
    """The store returns `connection_id`; the frontend reads `id`. Return both."""
    if isinstance(connection, dict):
        return {**connection, "id": connection.get("id") or connection.get("connection_id")}
    return connection
'''

DELETE_SELECTED_NEW = r'''const deleteSelected = async () => {
    if (selectedFiles.length === 0) return;
    setError(null); setSummary(null);
    try {
      const res = await api<{ success?: boolean; errors?: string[] }>(`/api/v1/data/delete-files/${projectId}`, {
        method: "POST",
        body: { file_ids: selectedFiles }
      });
      // the server reports failures as "file_id: reason": those files stay in the list
      const failed = selectedFiles.filter((id) => (res?.errors ?? []).some((e) => e.startsWith(id + ":")));
      setFiles(prev => prev.filter(f => !selectedFiles.includes(f.file_id) || failed.includes(f.file_id)));
      setSelectedFiles(failed);
      if (failed.length > 0) setError((res?.errors ?? []).join(" | "));
    } catch (err) {
      setError(err instanceof ApiError ? errorText(err) : String(err));
    }
  }'''

RESET_ALL_NEW = r'''const resetAll = async () => {
    setError(null); setSummary(null);
    try {
      setStep("reset");
      const res = await api<{ success?: boolean; errors?: string[] }>(
        `/api/v1/data/clear-documents/${projectId}`,
        { method: "DELETE" },
      );
      if (res && res.success === false) {
        throw new Error((res.errors ?? []).join(" | ") || "Clear failed");
      }
      // the documents are gone from the server: only Excel files stay in the browser list
      setFiles((prev) => prev.filter((f) => isExcelName(f.name)));
      setSelectedFiles([]);
      setStep("idle");
    } catch (err) {
      setError(err instanceof ApiError ? errorText(err) : String(err));
      setStep("idle");
    }
  }'''


# =====================================================================
# Helpers
# =====================================================================

def replace_once(s: str, old: str, new: str, what: str) -> str:
    n = s.count(old)
    if n != 1:
        raise ValueError(f"{what}: expected to find the text exactly once, found {n} times")
    return s.replace(old, new, 1)


def replace_function(s: str, start_marker: str, new_text: str, what: str) -> str:
    start = s.find(start_marker)
    if start < 0:
        raise ValueError(f"{what}: could not find '{start_marker}'")
    end = s.find("\n  };", start)
    if end < 0 or end - start > 2500:
        raise ValueError(f"{what}: could not find the end of the function")
    return s[:start] + new_text + s[end + len("\n  }"):]


# =====================================================================
# Patches
# =====================================================================

def patch_data_py(s: str) -> str:
    if "clear-documents" in s:
        return s
    s = replace_once(
        s,
        "from sqlalchemy import delete, text",
        "from sqlalchemy import bindparam, delete, text",
        "routes/data.py sqlalchemy import",
    )
    for needle in ("AssetTypeEnum", "ProjectController", "NLPController", "JSONResponse", "logger"):
        if needle not in s:
            raise ValueError(f"routes/data.py does not contain '{needle}'")
    return s.rstrip("\n") + "\n" + CLEAR_ENDPOINT


def patch_databases_py(s: str) -> str:
    if "_with_id" in s:
        return s
    s = replace_once(
        s,
        "_BAD_REQUEST = (ConnectionNotAllowed, ConnectionTestFailed)",
        "_BAD_REQUEST = (ConnectionNotAllowed, ConnectionTestFailed)" + DATABASES_HELPER,
        "routes/databases.py _BAD_REQUEST",
    )
    s = replace_once(
        s,
        '"connections": DatabaseConnectionController().list(project_id),',
        '"connections": [_with_id(c) for c in DatabaseConnectionController().list(project_id)],',
        "routes/databases.py list_connections",
    )
    return s


def patch_data_hook(s: str) -> str:
    if "clear-documents" in s:
        return s

    s = replace_once(
        s,
        "const Ctx = createContext<DataState | null>(null);",
        'const isExcelName = (n: string) => /\\.(xlsx|xls)$/i.test(n);\n\nconst Ctx = createContext<DataState | null>(null);',
        "hooks/data.tsx Ctx",
    )

    s = replace_function(s, "const deleteSelected = async () => {", DELETE_SELECTED_NEW, "hooks/data.tsx deleteSelected")
    s = replace_function(s, "const resetAll = async () => {", RESET_ALL_NEW, "hooks/data.tsx resetAll")

    # EXCEL_KEY is no longer used (the Excel list in the browser is kept); remove it so the build
    # does not fail on "unused variable"
    s2 = re.sub(r"^[ \t]*const EXCEL_KEY = .*\n", "", s, count=1, flags=re.M)
    if "EXCEL_KEY" in s2:
        raise ValueError("hooks/data.tsx: EXCEL_KEY is still used somewhere else")
    return s2


def patch_data_page(s: str) -> str:
    if "مسح المستندات" in s:
        return s
    s = replace_once(s, '<Trash2 className="size-4" /> مسح شامل', '<Trash2 className="size-4" /> مسح المستندات', "Data.tsx button label")
    s = replace_once(
        s,
        "<span>اختر ملفات معينة لحذفها، أو اضغط مسح شامل لحذف كل شيء.</span>",
        "<span>اختر ملفات معينة لحذفها، أو اضغط مسح المستندات لحذف كل المستندات (ملفات Excel وقواعد البيانات بتفضل).</span>",
        "Data.tsx helper text",
    )
    s = replace_once(
        s,
        '<p className="text-sm text-muted">هيتم مسح جميع الملفات والبيانات المرتبطة بها نهائياً. هل أنت متأكد؟</p>',
        '<p className="text-sm text-muted">هيتم مسح كل المستندات (PDF وصور ونصوص) مع بياناتها المفهرسة نهائياً. ملفات Excel وقواعد البيانات واتصالات SQL هتفضل زي ما هي. هل أنت متأكد؟</p>',
        "Data.tsx confirm text",
    )
    s = replace_once(s, '{t("data.resetAll.title")}', "مسح المستندات؟", "Data.tsx confirm title")
    s = replace_once(s, '{t("data.resetAll.confirm")}', "امسح المستندات", "Data.tsx confirm button")
    return s


def patch_databases_page(s: str) -> str:
    if "window.confirm" in s:
        return s
    s = replace_once(
        s,
        '<Button size="sm" variant="ghost" onClick={() => del.mutate(c.id)}><Trash2 className="size-4" /></Button>',
        '<Button size="sm" variant="ghost" onClick={() => { if (window.confirm("حذف الاتصال ده؟ (هيتشال من القايمة بس)")) del.mutate(c.id); }}><Trash2 className="size-4" /></Button>',
        "Databases.tsx trash button",
    )
    s = replace_once(
        s,
        '{conns.error && <div className="p-5"><Alert>{errorText(conns.error)}</Alert></div>}',
        '{conns.error && <div className="p-5"><Alert>{errorText(conns.error)}</Alert></div>}\n          {del.error && <div className="p-5"><Alert>{errorText(del.error)}</Alert></div>}',
        "Databases.tsx error alert",
    )
    return s


PATCHES = [
    (DATA_PY, patch_data_py),
    (DATABASES_PY, patch_databases_py),
    (DATA_HOOK, patch_data_hook),
    (DATA_PAGE, patch_data_page),
    (DATABASES_PAGE, patch_databases_page),
]


def main() -> int:
    results, errors = [], []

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
        elif DRY:
            print(f"  would patch     : {path}")
        else:
            shutil.copy2(path, str(path) + ".bak_clean")
            path.write_text(updated, encoding="utf-8")
            print(f"  patched         : {path}   (backup: {path.name}.bak_clean)")

    print("\nDry run only, nothing written." if DRY else "\nDone.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
