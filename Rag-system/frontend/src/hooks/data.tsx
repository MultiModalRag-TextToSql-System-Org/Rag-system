import { createContext, useContext, useEffect, useState, useCallback, type ReactNode } from "react";
import { useProject } from "@/hooks/project";
import { useI18n } from "@/i18n";
import { api, ApiError } from "@/lib/api";

export interface UploadedFile { file_id: string; name: string; size: number; uploaded_at: number; }
export type PipelineStep = "idle" | "upload" | "process" | "index" | "reset" | "done";

interface DataState {
  files: UploadedFile[];
  selectedFiles: string[]; // 👈 ضفنا دي
  toggleSelectFile: (id: string) => void; // 👈 ضفنا دي
  toggleSelectAll: () => void; // 👈 ضفنا دي
  upload: (fileList: FileList | null) => Promise<void>;
  addFile: (file: UploadedFile) => void;
  startPipeline: (chunkSize: number, overlap: number) => Promise<void>;
  deleteSelected: () => Promise<void>; // 👈 ضفنا دي
  resetAll: () => Promise<void>;
  step: PipelineStep;
  summary: { files: number; chunks: number; indexed: number } | null;
  error: string | null;
  clearError: () => void;
  removeFile: (id: string) => void;
}

const isExcelName = (n: string) => /\.(xlsx|xls)$/i.test(n);

const Ctx = createContext<DataState | null>(null);

export function DataProvider({ children }: { children: ReactNode }) {
  const { projectId } = useProject();
  const { errorText } = useI18n();

  const FILES_KEY = `rag.files.${projectId}`;

  const [files, setFiles] = useState<UploadedFile[]>(() => {
    try { return JSON.parse(localStorage.getItem(FILES_KEY) ?? "[]"); } catch { return []; }
  });

  const [selectedFiles, setSelectedFiles] = useState<string[]>([]);

  useEffect(() => {
    try { localStorage.setItem(FILES_KEY, JSON.stringify(files)); } catch {}
  }, [files, FILES_KEY]);

  const [step, setStep] = useState<PipelineStep>("idle");
  const [summary, setSummary] = useState<{ files: number; chunks: number; indexed: number } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const addFile = useCallback((file: UploadedFile) => {
    setFiles((prev) => {
      if (prev.some(f => f.file_id === file.file_id)) return prev;
      return [...prev, file];
    });
  }, []);

  const removeFile = useCallback((id: string) => {
    setFiles((prev) => prev.filter((x) => x.file_id !== id));
    setSelectedFiles((prev) => prev.filter((x) => x !== id));
  }, []);

  const toggleSelectFile = useCallback((id: string) => {
    setSelectedFiles(prev => prev.includes(id) ? prev.filter(x => x !== id) : [...prev, id]);
  }, []);

  const toggleSelectAll = useCallback(() => {
    if (selectedFiles.length === files.length) setSelectedFiles([]);
    else setSelectedFiles(files.map(f => f.file_id));
  }, [selectedFiles.length, files]);

  const upload = async (selected: FileList | null) => {
    if (!selected?.length) return;
    setError(null); setSummary(null); setStep("upload");
    try {
      const added: UploadedFile[] = [];
      for (const file of Array.from(selected)) {
        const fd = new FormData();
        fd.append("file", file);
        const res = await api<{ file_id?: string; asset_name?: string }>(`/api/v1/data/upload/${projectId}`, { body: fd });
        if (res.file_id && res.asset_name) {
          added.push({ file_id: res.asset_name, name: file.name, size: file.size, uploaded_at: Date.now() });
        }
      }
      setFiles((prev) => [...prev, ...added]);
      setStep("idle");
    } catch (err) {
      setError(err instanceof ApiError ? errorText(err) : String(err));
      setStep("idle");
    }
  };

  const startPipeline = async (chunkSize: number, overlap: number) => {
    setError(null);
    setSummary(null);
    setStep("process");

    try {
      // Submit one Celery job: processing + chunking + indexing.
      const submitted = await api<{ job_id: string; status: string }>(
        `/api/v1/data/jobs/process/${projectId}`,
        {
          method: "POST",
          body: {
            chunk_size: chunkSize,
            overlap_size: overlap,
            do_reset: 0,
          },
        },
      );

      if (!submitted.job_id) {
        throw new Error("السيرفر لم يرجع رقم مهمة Celery.");
      }

      // Poll the job until Celery reports SUCCESS or FAILURE.
      const delay = (ms: number) =>
        new Promise((resolve) => window.setTimeout(resolve, ms));

      for (let attempt = 0; attempt < 1800; attempt++) {
        await delay(2000);

        const job = await api<{
          job_id: string;
          status: string;
          result?: {
            success?: boolean;
            processed_files?: number;
            inserted_chunks?: number;
            indexed_chunks?: number;
            failed_files?: unknown[];
          };
          error?: string;
          progress?: { stage?: string };
        }>(`/api/v1/data/jobs/${submitted.job_id}`);

        if (job.status === "FAILURE") {
          throw new Error(job.error || "Celery task failed.");
        }

        if (job.status === "SUCCESS") {
          const result = job.result;
          if (!result?.success) {
            throw new Error("انتهت المهمة لكن النتيجة لم تؤكد نجاح المعالجة.");
          }

          setStep("done");
          setSummary({
            files: result.processed_files ?? 0,
            chunks: result.inserted_chunks ?? 0,
            indexed: result.indexed_chunks ?? 0,
          });
          return;
        }

        if (job.status === "STARTED" && job.progress?.stage === "indexing") {
          setStep("index");
        } else {
          setStep("process");
        }
      }

      throw new Error(
        "انتهت مهلة متابعة المهمة. قد تكون المعالجة ما زالت مستمرة على السيرفر؛ راجع حالة Celery قبل إعادة تشغيلها.",
      );
    } catch (err) {
      setError(err instanceof ApiError ? errorText(err) : String(err));
      setStep("idle");
    }
  };

  const deleteSelected = async () => {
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
  };

  const resetAll = async () => {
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
  };

  return (
    <Ctx.Provider value={{ files, selectedFiles, toggleSelectFile, toggleSelectAll, upload, addFile, startPipeline, deleteSelected, resetAll, step, summary, error, clearError: () => setError(null), removeFile }}>
      {children}
    </Ctx.Provider>
  );
}

export function useData() {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useData must be used inside DataProvider");
  return ctx;
}