"use client";

import { ChangeEvent, FormEvent, useCallback, useEffect, useState } from "react";

import {
  AskResponse,
  DocumentCategory,
  DocumentItem,
  HealthResponse,
  askCopilot,
  deleteDocumentById,
  fetchDocuments,
  fetchHealth,
  uploadPdf,
  uploadPdfViaS3Presign,
} from "@/lib/api";

const SAMPLE_QUESTIONS: Record<DocumentCategory, string[]> = {
  normativa: [
    "¿Cuál es la alícuota general del IVA y qué productos están exentos según el Artículo 18?",
    "¿Cómo se calcula el IGTF del 3% si un cliente paga parte en dólares y parte en bolívares?",
    "¿Cuántos días de garantía de prestaciones sociales se depositan por trimestre según el Artículo 142?",
    "¿Cuál es el precio del Bitcoin hoy? (prueba de abstención)",
  ],
  runbooks: [
    "¿Cuáles son los pasos de rollback ante un fallo de despliegue?",
    "¿Cómo verificar errores de la Lambda de ingesta en CloudWatch?",
  ],
};

const CONFIDENCE_STYLES: Record<AskResponse["confidence"], string> = {
  high: "bg-emerald-500/20 text-emerald-300 border-emerald-500/40",
  medium: "bg-amber-500/20 text-amber-300 border-amber-500/40",
  low: "bg-rose-500/20 text-rose-300 border-rose-500/40",
};

const CONFIDENCE_LABELS: Record<AskResponse["confidence"], string> = {
  high: "Confianza Alta",
  medium: "Confianza Media",
  low: "Confianza Baja",
};

export default function HomePage() {
  const [activeTab, setActiveTab] = useState<DocumentCategory>("normativa");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [loadingDocs, setLoadingDocs] = useState(false);

  const [uploading, setUploading] = useState(false);
  const [uploadStep, setUploadStep] = useState<string | null>(null);
  const [uploadSuccess, setUploadSuccess] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [askError, setAskError] = useState<string | null>(null);
  const [result, setResult] = useState<AskResponse | null>(null);

  const loadDocuments = useCallback(async (category: DocumentCategory) => {
    setLoadingDocs(true);
    try {
      const items = await fetchDocuments(category);
      setDocuments(items);
    } catch {
      setDocuments([]);
    } finally {
      setLoadingDocs(false);
    }
  }, []);

  useEffect(() => {
    fetchHealth()
      .then(setHealth)
      .catch(() => setHealth(null));
  }, []);

  useEffect(() => {
    setResult(null);
    setAskError(null);
    loadDocuments(activeTab);
  }, [activeTab, loadDocuments]);

  async function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;

    setUploading(true);
    setUploadStep("Iniciando subida...");
    setUploadSuccess(null);
    setUploadError(null);
    try {
      let savedDoc: DocumentItem;
      let modeLabel: string;
      if (health?.storage_mode === "s3") {
        savedDoc = await uploadPdfViaS3Presign(file, activeTab, setUploadStep);
        modeLabel = "vía S3 Presigned URL";
      } else {
        setUploadStep("Procesando PDF y generando embeddings...");
        savedDoc = await uploadPdf(file, activeTab);
        modeLabel = "en modo local";
      }
      setDocuments((prev) => [savedDoc, ...prev.filter((d) => d.id !== savedDoc.id)]);
      setUploadSuccess(
        `Guardado con éxito (${modeLabel}): ${savedDoc.filename} · ${savedDoc.page_count ?? 0} págs · ${savedDoc.chunk_count} chunks`,
      );
      await loadDocuments(activeTab);
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Error subiendo PDF");
    } finally {
      setUploading(false);
      setUploadStep(null);
      event.target.value = "";
    }
  }

  async function handleDelete(docId: string) {
    try {
      await deleteDocumentById(docId);
      await loadDocuments(activeTab);
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Error eliminando documento");
    }
  }

  async function handleAskSubmit(event: FormEvent) {
    event.preventDefault();
    if (!question.trim() || asking) return;

    setAsking(true);
    setAskError(null);
    try {
      const data = await askCopilot(question.trim(), activeTab);
      setResult(data);
    } catch (err) {
      setAskError(err instanceof Error ? err.message : "Error consultando el copiloto");
    } finally {
      setAsking(false);
    }
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-7xl flex-col gap-6 p-6">
      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 pb-4">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="text-2xl font-semibold tracking-tight">DocCopilot</h1>
            <span
              className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${health?.status === "ok"
                ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                : "border-slate-700 bg-slate-800 text-slate-400"
                }`}
            >
              {health?.status === "ok"
                ? `API Online · pgvector ${health.pgvector_version} · ${health.storage_mode === "s3" ? "S3 Presigned" : "Local"
                }`
                : "API desconectada"}
            </span>
          </div>
          <p className="mt-1 text-sm text-slate-400">
            RAG Híbrido (pgvector + tsvector + RRF) con citas verificables y guardrails
          </p>
        </div>

        <nav className="flex rounded-lg border border-slate-800 bg-slate-900 p-1 text-sm">
          <button
            type="button"
            onClick={() => setActiveTab("normativa")}
            className={`rounded-md px-3 py-1.5 font-medium transition ${activeTab === "normativa"
              ? "bg-emerald-600 text-white"
              : "text-slate-400 hover:text-slate-200"
              }`}
          >
            Normativa Contable / Fiscal
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("runbooks")}
            className={`rounded-md px-3 py-1.5 font-medium transition ${activeTab === "runbooks"
              ? "bg-emerald-600 text-white"
              : "text-slate-400 hover:text-slate-200"
              }`}
          >
            Runbooks Técnicos
          </button>
        </nav>
      </header>

      <section className="grid flex-1 gap-6 lg:grid-cols-12">
        {/* Columna izquierda: Biblioteca de PDFs */}
        <aside className="flex flex-col gap-4 rounded-xl border border-slate-800 bg-slate-900/60 p-4 lg:col-span-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
              Documentos ({activeTab})
            </h2>
            <span className="text-xs text-slate-500">{documents.length} cargados</span>
          </div>

          <label className="flex cursor-pointer flex-col items-center justify-center rounded-lg border border-dashed border-slate-700 bg-slate-950/60 px-4 py-5 text-center transition hover:border-emerald-500/60">
            <span className="text-sm font-medium text-slate-200">
              {uploading ? uploadStep || "Procesando PDF..." : "Subir documento PDF"}
            </span>
            <span className="mt-1 text-xs text-slate-500">
              Máx. 10 MB · solo .pdf{" "}
              {health?.storage_mode === "s3" ? "· vía S3 Presigned URL" : ""}
            </span>
            <input
              type="file"
              accept=".pdf,application/pdf"
              disabled={uploading}
              onChange={handleFileChange}
              className="hidden"
            />
          </label>

          {uploadSuccess && (
            <p className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-2.5 text-xs text-emerald-300">
              ✓ {uploadSuccess}
            </p>
          )}

          {uploadError && (
            <p className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-xs text-rose-300">
              {uploadError}
            </p>
          )}

          <div className="flex flex-col gap-2 overflow-y-auto">
            {loadingDocs ? (
              <p className="text-sm text-slate-500">Cargando documentos...</p>
            ) : documents.length === 0 ? (
              <p className="text-sm text-slate-500">
                Aún no hay PDFs en esta pestaña. Sube los archivos de{" "}
                <code className="text-slate-300">data/sample_pdfs/</code> para empezar.
              </p>
            ) : (
              documents.map((doc) => (
                <div
                  key={doc.id}
                  className="flex items-start justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/70 p-3"
                >
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium text-slate-200">{doc.filename}</p>
                    <p className="mt-1 text-xs text-slate-400">
                      {doc.page_count ?? 0} págs · {doc.chunk_count} chunks ·{" "}
                      <span
                        className={
                          doc.status === "ready"
                            ? "text-emerald-400"
                            : doc.status === "failed"
                              ? "text-rose-400"
                              : "text-amber-400"
                        }
                      >
                        {doc.status}
                      </span>
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleDelete(doc.id)}
                    className="rounded px-2 py-1 text-xs text-slate-500 hover:bg-slate-800 hover:text-rose-300"
                    title="Eliminar documento"
                  >
                    Eliminar
                  </button>
                </div>
              ))
            )}
          </div>
        </aside>

        {/* Columna derecha: Consulta + Citas Verificables */}
        <div className="flex flex-col gap-5 rounded-xl border border-slate-800 bg-slate-900/60 p-5 lg:col-span-8">
          <form onSubmit={handleAskSubmit} className="flex flex-col gap-3">
            <label htmlFor="question" className="text-sm font-medium text-slate-200">
              Haz una pregunta sobre tus documentos de <span className="text-emerald-400">{activeTab}</span>
            </label>
            <div className="flex gap-2">
              <input
                id="question"
                type="text"
                maxLength={500}
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="Ej: ¿Cuál es la alícuota del IGTF para pagos en divisas?"
                className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm text-slate-100 placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
              />
              <button
                type="submit"
                disabled={asking || question.trim().length < 3}
                className="rounded-lg bg-emerald-600 px-5 py-2.5 text-sm font-medium text-white transition hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {asking ? "Consultando..." : "Preguntar"}
              </button>
            </div>

            <div className="flex flex-wrap gap-2">
              {SAMPLE_QUESTIONS[activeTab].map((sample) => (
                <button
                  key={sample}
                  type="button"
                  onClick={() => setQuestion(sample.replace(" (prueba de abstención)", ""))}
                  className="rounded-full border border-slate-800 bg-slate-950/80 px-3 py-1 text-xs text-slate-400 transition hover:border-slate-600 hover:text-slate-200"
                >
                  {sample}
                </button>
              ))}
            </div>
          </form>

          {askError && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-300">
              {askError}
            </div>
          )}

          {result && (
            <div className="flex flex-col gap-4">
              <div className="rounded-xl border border-slate-800 bg-slate-950/80 p-4">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <span
                    className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${CONFIDENCE_STYLES[result.confidence]}`}
                  >
                    {result.answered ? CONFIDENCE_LABELS[result.confidence] : "Abstención Segura"}
                  </span>
                  <span className="text-xs text-slate-500">
                    Chunks recuperados: {result.retrieved_chunks_count} · Similitud máx:{" "}
                    {(result.max_similarity * 100).toFixed(1)}%
                  </span>
                </div>
                <p className="whitespace-pre-wrap text-sm leading-relaxed text-slate-100">
                  {result.answer}
                </p>
              </div>

              <div className="flex flex-col gap-2.5">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Citas Verificadas ({result.citations.length})
                </h3>
                {result.citations.length === 0 ? (
                  <p className="text-xs text-slate-500">
                    Sin citas (el sistema se abstuvo de responder para evitar alucinaciones).
                  </p>
                ) : (
                  result.citations.map((cite, idx) => (
                    <article
                      key={cite.chunk_id}
                      className="rounded-lg border border-emerald-500/25 bg-emerald-950/15 p-3.5"
                    >
                      <div className="flex items-center justify-between gap-2 text-xs">
                        <span className="font-semibold text-emerald-300">
                          [{idx + 1}] {cite.document_name}
                        </span>
                        <span className="rounded bg-slate-900 px-2 py-0.5 text-slate-300">
                          Página {cite.page_number ?? "N/A"}
                        </span>
                      </div>
                      <blockquote className="mt-2 border-l-2 border-emerald-500/40 pl-3 text-xs italic leading-relaxed text-slate-300">
                        &ldquo;{cite.quote}&rdquo;
                      </blockquote>
                    </article>
                  ))
                )}
              </div>
            </div>
          )}
        </div>
      </section>
    </main>
  );
}
