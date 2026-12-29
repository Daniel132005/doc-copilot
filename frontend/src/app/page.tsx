"use client";

import { ChangeEvent, DragEvent, FormEvent, useCallback, useEffect, useMemo, useState } from "react";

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

interface HistoryEntry {
  id: string;
  question: string;
  category: DocumentCategory;
  response: AskResponse;
  timestamp: string;
}

const SIMILARITY_THRESHOLD_PCT = 62;

const SAMPLE_QUESTIONS: Record<DocumentCategory, { label: string; prompt: string; trap?: boolean }[]> = {
  normativa: [
    {
      label: "IVA & Exenciones (Art. 18)",
      prompt: "¿Cuál es la alícuota general del IVA y qué productos están exentos según el Artículo 18?",
    },
    {
      label: "IGTF Pago Mixto (3%)",
      prompt: "¿Cómo se calcula el IGTF del 3% si un cliente paga parte en dólares y parte en bolívares?",
    },
    {
      label: "Prestaciones (Art. 142)",
      prompt: "¿Cuántos días de garantía de prestaciones sociales se depositan por trimestre según el Artículo 142?",
    },
    {
      label: "ISLR & Prescripción COT",
      prompt: "¿Cuál es el plazo de prescripción del COT y qué retención de ISLR aplica a honorarios de una persona jurídica?",
    },
    {
      label: "Prueba de abstención",
      prompt: "¿Cuál es el precio actual del Bitcoin en dólares hoy?",
      trap: true,
    },
  ],
  runbooks: [
    {
      label: "Rollback de despliegue",
      prompt: "¿Cuáles son los pasos de rollback ante un fallo de despliegue?",
    },
    {
      label: "Errores en CloudWatch",
      prompt: "¿Cómo verificar errores de la Lambda de ingesta en CloudWatch?",
    },
  ],
};

const CONFIDENCE_META: Record<
  AskResponse["confidence"],
  { label: string; badge: string; dot: string }
> = {
  high: {
    label: "Confianza alta",
    badge: "border-teal-400/35 bg-teal-400/10 text-teal-200",
    dot: "bg-teal-300",
  },
  medium: {
    label: "Confianza media",
    badge: "border-amber-400/35 bg-amber-400/10 text-amber-200",
    dot: "bg-amber-300",
  },
  low: {
    label: "Baja evidencia",
    badge: "border-rose-400/35 bg-rose-400/10 text-rose-200",
    dot: "bg-rose-400",
  },
};

function formatGuardrailLabel(reason: string | null | undefined): string | null {
  if (!reason) return null;
  const map: Record<string, string> = {
    prompt_injection: "Bloqueado: intento de prompt injection",
    low_similarity_abstention: "Corte temprano: similitud < 62% (sin llamar al LLM)",
    no_documents_retrieved: "Sin documentos indexados en esta categoría",
    invalid_citations_abstained: "Abstención: citas no verificables descartadas",
    hallucinated_citations_filtered: "Guardrail activo: cita no respaldada filtrada",
  };
  return map[reason] || reason;
}

export default function HomePage() {
  const [activeTab, setActiveTab] = useState<DocumentCategory>("normativa");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [loadingDocs, setLoadingDocs] = useState(false);
  const [docSearch, setDocSearch] = useState("");

  const [isDragging, setIsDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadStep, setUploadStep] = useState<string | null>(null);
  const [uploadStepIdx, setUploadStepIdx] = useState<number>(0);
  const [uploadSuccess, setUploadSuccess] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [askError, setAskError] = useState<string | null>(null);
  const [result, setResult] = useState<AskResponse | null>(null);
  const [activeQuestion, setActiveQuestion] = useState<string | null>(null);
  const [history, setHistory] = useState<HistoryEntry[]>([]);
  const [copiedId, setCopiedId] = useState<string | null>(null);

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

  const refreshConnection = useCallback(async () => {
    try {
      const h = await fetchHealth();
      setHealth(h);
      if (h.status === "ok") {
        setUploadError(null);
        setAskError(null);
        await loadDocuments(activeTab);
      }
    } catch {
      setHealth(null);
    }
  }, [activeTab, loadDocuments]);

  useEffect(() => {
    fetchHealth()
      .then(setHealth)
      .catch(() => setHealth(null));
  }, []);

  const isApiOnline = health?.status === "ok";

  useEffect(() => {
    setResult(null);
    setActiveQuestion(null);
    setAskError(null);
    setDocSearch("");
    loadDocuments(activeTab);
  }, [activeTab, loadDocuments]);

  const filteredDocs = useMemo(() => {
    const q = docSearch.trim().toLowerCase();
    if (!q) return documents;
    return documents.filter((d) => d.filename.toLowerCase().includes(q));
  }, [documents, docSearch]);

  const libraryStats = useMemo(() => {
    const pages = documents.reduce((acc, d) => acc + (d.page_count ?? 0), 0);
    const chunks = documents.reduce((acc, d) => acc + (d.chunk_count ?? 0), 0);
    return { docs: documents.length, pages, chunks };
  }, [documents]);

  async function processUpload(file: File) {
    if (!isApiOnline) {
      setUploadError(
        "El backend está desconectado. Enciéndelo en el puerto 8000 y pulsa «Reintentar».",
      );
      return;
    }
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      setUploadError("Solo se permiten archivos PDF (.pdf).");
      return;
    }
    if (file.size === 0) {
      setUploadError("El archivo PDF está vacío.");
      return;
    }
    if (file.size > 10 * 1024 * 1024) {
      setUploadError("El archivo supera el límite de 10 MB.");
      return;
    }

    setUploading(true);
    setUploadStep("Iniciando subida...");
    setUploadStepIdx(1);
    setUploadSuccess(null);
    setUploadError(null);

    try {
      let savedDoc: DocumentItem;
      let modeLabel: string;
      if (health?.storage_mode === "s3") {
        savedDoc = await uploadPdfViaS3Presign(file, activeTab, (label) => {
          setUploadStep(label);
          if (label.startsWith("1/3")) setUploadStepIdx(1);
          else if (label.startsWith("2/3")) setUploadStepIdx(2);
          else if (label.startsWith("3/3")) setUploadStepIdx(3);
        });
        modeLabel = "S3 Presigned";
      } else {
        setUploadStep("Procesando PDF y generando embeddings...");
        setUploadStepIdx(2);
        savedDoc = await uploadPdf(file, activeTab);
        modeLabel = "Local";
      }
      setDocuments((prev) => [savedDoc, ...prev.filter((d) => d.id !== savedDoc.id)]);
      setUploadSuccess(
        `${savedDoc.filename} · ${savedDoc.page_count ?? 0} págs · ${savedDoc.chunk_count} chunks (${modeLabel})`,
      );
      await loadDocuments(activeTab);
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Error subiendo PDF");
    } finally {
      setUploading(false);
      setUploadStep(null);
      setUploadStepIdx(0);
    }
  }

  async function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (file) await processUpload(file);
  }

  function handleDragOver(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault();
    if (!uploading) setIsDragging(true);
  }

  function handleDragLeave(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault();
    setIsDragging(false);
  }

  async function handleDrop(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault();
    setIsDragging(false);
    if (uploading) return;
    const file = event.dataTransfer.files?.[0];
    if (file) await processUpload(file);
  }

  async function handleDelete(docId: string) {
    try {
      await deleteDocumentById(docId);
      setDocuments((prev) => prev.filter((d) => d.id !== docId));
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Error eliminando documento");
    }
  }

  async function executeQuestion(rawQuestion: string) {
    const cleaned = rawQuestion.trim();
    if (!isApiOnline) {
      setAskError(
        "El backend está desconectado. Enciéndelo en el puerto 8000 y pulsa «Reintentar».",
      );
      return;
    }
    if (cleaned.length < 3 || asking) return;

    setQuestion(cleaned);
    setAsking(true);
    setAskError(null);
    setActiveQuestion(cleaned);

    try {
      const data = await askCopilot(cleaned, activeTab);
      setResult(data);
      const entry: HistoryEntry = {
        id: data.request_id || `${Date.now()}`,
        question: cleaned,
        category: activeTab,
        response: data,
        timestamp: new Date().toLocaleTimeString("es-VE", {
          hour: "2-digit",
          minute: "2-digit",
        }),
      };
      setHistory((prev) => [entry, ...prev.filter((h) => h.question !== cleaned)].slice(0, 8));
    } catch (err) {
      setAskError(err instanceof Error ? err.message : "Error consultando el copiloto");
    } finally {
      setAsking(false);
    }
  }

  async function handleAskSubmit(event: FormEvent) {
    event.preventDefault();
    await executeQuestion(question);
  }

  async function copyQuote(chunkId: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(chunkId);
      setTimeout(() => setCopiedId((curr) => (curr === chunkId ? null : curr)), 1600);
    } catch {
      // clipboard no disponible
    }
  }

  const maxSimPct = result ? Math.max(0, Math.min(100, result.max_similarity * 100)) : 0;
  const guardrailNote = formatGuardrailLabel(result?.guardrail_reason);
  const simBarColor =
    maxSimPct >= 68 ? "bg-teal-400" : maxSimPct >= SIMILARITY_THRESHOLD_PCT ? "bg-amber-400" : "bg-rose-400";

  return (
    <div className="bg-lab-grid min-h-screen">
      <div className="mx-auto flex min-h-screen max-w-[1400px] flex-col gap-5 px-4 py-5 sm:px-6 lg:px-8">
        {/* Topbar editorial */}
        <header className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-white/[0.08] bg-zinc-950/70 px-5 py-3.5 backdrop-blur-xl">
          <div className="flex items-center gap-3.5">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-teal-400/30 bg-gradient-to-br from-teal-400/20 to-amber-400/10 font-mono text-sm font-bold tracking-tighter text-teal-200 shadow-inner shadow-teal-400/10">
              DC
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2.5">
                <h1 className="text-lg font-semibold tracking-tight text-zinc-50">DocCopilot</h1>
                <span
                  className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-mono text-[11px] ${
                    health?.status === "ok"
                      ? "border-teal-400/25 bg-teal-400/10 text-teal-300"
                      : "border-zinc-700 bg-zinc-900 text-zinc-400"
                  }`}
                >
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      health?.status === "ok" ? "bg-teal-300 shadow-[0_0_8px_#2dd4bf]" : "bg-zinc-500"
                    }`}
                  />
                  {health?.status === "ok"
                    ? `pgvector ${health.pgvector_version} · ${
                        health.storage_mode === "s3" ? "S3 Presigned" : "Local"
                      }`
                    : "API offline"}
                </span>
              </div>
              <p className="text-xs text-zinc-400">
                RAG híbrido con grounding estricto, citas por página y guardrails auditables
              </p>
            </div>
          </div>

          <nav
            aria-label="Dominio documental"
            className="flex rounded-xl border border-white/[0.08] bg-zinc-900/80 p-1 text-xs"
          >
            <button
              type="button"
              onClick={() => setActiveTab("normativa")}
              className={`rounded-lg px-3.5 py-2 font-medium transition ${
                activeTab === "normativa"
                  ? "bg-zinc-100 text-zinc-950 shadow-sm"
                  : "text-zinc-400 hover:text-zinc-100"
              }`}
            >
              Normativa Contable / Fiscal
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("runbooks")}
              className={`rounded-lg px-3.5 py-2 font-medium transition ${
                activeTab === "runbooks"
                  ? "bg-zinc-100 text-zinc-950 shadow-sm"
                  : "text-zinc-400 hover:text-zinc-100"
              }`}
            >
              Runbooks Técnicos
            </button>
          </nav>
        </header>

        {/* Banner cuando la API está desconectada */}
        {!isApiOnline && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-400/30 bg-amber-400/10 px-4 py-3 text-xs text-amber-200">
            <div className="flex items-center gap-2.5">
              <span className="h-2 w-2 rounded-full bg-amber-400" />
              <span>
                La API no responde en <code className="font-mono">http://localhost:8000</code>.
                Enciende el backend con <code className="font-mono">uvicorn</code> para subir PDFs o consultar.
              </span>
            </div>
            <button
              type="button"
              onClick={refreshConnection}
              className="shrink-0 rounded-lg border border-amber-400/40 bg-amber-400/15 px-3 py-1 font-medium text-amber-100 transition hover:bg-amber-400/25"
            >
              Reintentar
            </button>
          </div>
        )}

        {/* Cuerpo principal */}
        <section className="grid flex-1 gap-5 lg:grid-cols-12">
          {/* Bóveda documental */}
          <aside className="flex flex-col gap-4 rounded-2xl border border-white/[0.08] bg-zinc-950/65 p-4 backdrop-blur-md lg:col-span-4 xl:col-span-3">
            <div className="flex items-end justify-between">
              <div>
                <h2 className="text-xs font-semibold uppercase tracking-[0.14em] text-zinc-400">
                  Bóveda documental
                </h2>
                <p className="mt-0.5 text-xs capitalize text-zinc-500">Dominio: {activeTab}</p>
              </div>
              <span className="font-mono text-[11px] text-zinc-400">
                {libraryStats.docs} PDFs · {libraryStats.chunks} ch
              </span>
            </div>

            {/* Dropzone */}
            <label
              onDragOver={handleDragOver}
              onDragLeave={handleDragLeave}
              onDrop={handleDrop}
              className={`group relative flex cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed px-4 py-5 text-center transition ${
                isDragging
                  ? "border-teal-400 bg-teal-400/10"
                  : uploading
                    ? "border-amber-400/50 bg-amber-400/5"
                    : "border-white/15 bg-zinc-900/40 hover:border-teal-400/50 hover:bg-zinc-900/70"
              }`}
            >
              <div
                className={`mb-2.5 flex h-9 w-9 items-center justify-center rounded-lg border transition ${
                  isDragging
                    ? "border-teal-400/50 bg-teal-400/20 text-teal-200"
                    : "border-white/10 bg-zinc-900 text-zinc-300 group-hover:border-teal-400/40 group-hover:text-teal-200"
                }`}
              >
                <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.8}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M12 16V4m0 0-4 4m4-4 4 4M4 16v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" />
                </svg>
              </div>
              <span className="text-xs font-medium text-zinc-100">
                {uploading ? uploadStep || "Procesando..." : isDragging ? "Suelta el PDF aquí" : "Arrastra un PDF o haz clic"}
              </span>
              <span className="mt-1 font-mono text-[10px] text-zinc-500">
                Máx. 10 MB {health?.storage_mode === "s3" ? "· Presigned PUT → S3" : "· Local"}
              </span>

              {uploading && (
                <div className="mt-3 flex w-full items-center gap-1.5">
                  {[1, 2, 3].map((step) => (
                    <div
                      key={step}
                      className={`h-1 flex-1 rounded-full transition-all ${
                        uploadStepIdx >= step ? "bg-amber-400" : "bg-zinc-800"
                      }`}
                    />
                  ))}
                </div>
              )}

              <input
                type="file"
                accept=".pdf,application/pdf"
                disabled={uploading}
                onChange={handleFileChange}
                className="hidden"
              />
            </label>

            {uploadSuccess && (
              <div className="flex items-start justify-between gap-2 rounded-xl border border-teal-400/30 bg-teal-400/10 p-2.5 text-xs text-teal-200">
                <p className="leading-snug">✓ {uploadSuccess}</p>
                <button
                  type="button"
                  onClick={() => setUploadSuccess(null)}
                  className="text-teal-300/70 hover:text-teal-100"
                  aria-label="Cerrar aviso"
                >
                  ×
                </button>
              </div>
            )}

            {uploadError && (
              <div className="rounded-xl border border-rose-400/30 bg-rose-400/10 p-2.5 text-xs text-rose-200">
                {uploadError}
              </div>
            )}

            {/* Stats compactos */}
            <div className="grid grid-cols-3 gap-2">
              <div className="rounded-lg border border-white/[0.06] bg-zinc-900/50 px-2.5 py-2 text-center">
                <p className="font-mono text-sm font-semibold text-zinc-100">{libraryStats.docs}</p>
                <p className="text-[10px] text-zinc-500">Archivos</p>
              </div>
              <div className="rounded-lg border border-white/[0.06] bg-zinc-900/50 px-2.5 py-2 text-center">
                <p className="font-mono text-sm font-semibold text-zinc-100">{libraryStats.pages}</p>
                <p className="text-[10px] text-zinc-500">Páginas</p>
              </div>
              <div className="rounded-lg border border-white/[0.06] bg-zinc-900/50 px-2.5 py-2 text-center">
                <p className="font-mono text-sm font-semibold text-zinc-100">{libraryStats.chunks}</p>
                <p className="text-[10px] text-zinc-500">Chunks</p>
              </div>
            </div>

            {/* Buscador de biblioteca */}
            {documents.length > 0 && (
              <input
                type="search"
                value={docSearch}
                onChange={(e) => setDocSearch(e.target.value)}
                placeholder="Filtrar documentos..."
                className="w-full rounded-lg border border-white/[0.08] bg-zinc-900/60 px-3 py-1.5 text-xs text-zinc-200 placeholder-zinc-500 focus:border-teal-400/50 focus:outline-none"
              />
            )}

            {/* Lista de documentos */}
            <div className="thin-scroll flex max-h-[420px] flex-col gap-2 overflow-y-auto pr-1">
              {loadingDocs ? (
                <div className="flex flex-col gap-2">
                  {[1, 2, 3].map((i) => (
                    <div key={i} className="h-14 animate-pulse rounded-xl bg-zinc-900/70" />
                  ))}
                </div>
              ) : filteredDocs.length === 0 ? (
                <p className="rounded-xl border border-white/[0.05] bg-zinc-900/30 p-3 text-center text-xs text-zinc-500">
                  {documents.length === 0
                    ? "Sube PDFs en esta pestaña para indexarlos."
                    : "Sin coincidencias para ese filtro."}
                </p>
              ) : (
                filteredDocs.map((doc) => (
                  <div
                    key={doc.id}
                    className="group flex items-center justify-between gap-2.5 rounded-xl border border-white/[0.06] bg-zinc-900/45 p-2.5 transition hover:border-white/15 hover:bg-zinc-900/80"
                  >
                    <div className="flex min-w-0 items-center gap-2.5">
                      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-white/[0.08] bg-zinc-950 font-mono text-[10px] font-semibold text-zinc-400">
                        PDF
                      </div>
                      <div className="min-w-0">
                        <p className="truncate text-xs font-medium text-zinc-100" title={doc.filename}>
                          {doc.filename}
                        </p>
                        <p className="mt-0.5 flex items-center gap-1.5 font-mono text-[10px] text-zinc-500">
                          <span>{doc.page_count ?? 0}p</span>
                          <span>·</span>
                          <span>{doc.chunk_count}ch</span>
                          <span>·</span>
                          <span
                            className={
                              doc.status === "ready"
                                ? "text-teal-400"
                                : doc.status === "failed"
                                  ? "text-rose-400"
                                  : "text-amber-400"
                            }
                          >
                            {doc.status}
                          </span>
                        </p>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleDelete(doc.id)}
                      className="shrink-0 rounded-md px-2 py-1 text-[11px] text-zinc-500 opacity-70 transition hover:bg-rose-500/15 hover:text-rose-300 group-hover:opacity-100"
                      title="Eliminar documento"
                    >
                      Borrar
                    </button>
                  </div>
                ))
              )}
            </div>
          </aside>

          {/* Mesa de consulta y evidencia */}
          <div className="flex flex-col gap-5 lg:col-span-8 xl:col-span-9">
            {/* Composer */}
            <form
              onSubmit={handleAskSubmit}
              className="rounded-2xl border border-white/[0.08] bg-zinc-950/70 p-4 backdrop-blur-md sm:p-5"
            >
              <div className="mb-2.5 flex items-center justify-between">
                <label htmlFor="question" className="text-xs font-semibold uppercase tracking-[0.14em] text-zinc-400">
                  Consulta con evidencia · <span className="text-teal-300">{activeTab}</span>
                </label>
                <span className="font-mono text-[11px] text-zinc-500">{question.length}/500</span>
              </div>

              <div className="flex flex-col gap-2.5 sm:flex-row">
                <input
                  id="question"
                  type="text"
                  maxLength={500}
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                  placeholder="Pregunta por un artículo, tasa, plazo o concepto exacto..."
                  className="flex-1 rounded-xl border border-white/10 bg-zinc-900/80 px-4 py-3 text-sm text-zinc-100 placeholder-zinc-500 transition focus:border-teal-400/60 focus:bg-zinc-900 focus:outline-none focus:ring-2 focus:ring-teal-400/15"
                />
                <button
                  type="submit"
                  disabled={asking || question.trim().length < 3}
                  className="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl bg-teal-400 px-6 py-3 text-sm font-semibold text-zinc-950 transition hover:bg-teal-300 disabled:cursor-not-allowed disabled:bg-zinc-800 disabled:text-zinc-500"
                >
                  {asking ? (
                    <>
                      <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-zinc-950/30 border-t-zinc-950" />
                      Analizando...
                    </>
                  ) : (
                    "Consultar"
                  )}
                </button>
              </div>

              <div className="mt-3 flex flex-wrap gap-2">
                {SAMPLE_QUESTIONS[activeTab].map((sample) => (
                  <button
                    key={sample.label}
                    type="button"
                    disabled={asking}
                    onClick={() => executeQuestion(sample.prompt)}
                    className={`rounded-full border px-3 py-1 text-xs transition ${
                      sample.trap
                        ? "border-rose-400/25 bg-rose-400/5 text-rose-300/90 hover:border-rose-400/50 hover:bg-rose-400/10"
                        : "border-white/[0.08] bg-zinc-900/70 text-zinc-300 hover:border-teal-400/40 hover:text-teal-200"
                    }`}
                  >
                    {sample.label}
                  </button>
                ))}
              </div>
            </form>

            {askError && (
              <div className="rounded-xl border border-rose-400/35 bg-rose-400/10 p-4 text-sm text-rose-200">
                {askError}
              </div>
            )}

            {/* Respuesta + Telemetría + Citas */}
            {result ? (
              <div className="flex flex-col gap-4">
                <article className="rounded-2xl border border-white/[0.08] bg-zinc-950/75 p-5 backdrop-blur-md">
                  <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.06] pb-3.5">
                    <div className="flex flex-wrap items-center gap-2">
                      {result.answered ? (
                        <span
                          className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium ${CONFIDENCE_META[result.confidence].badge}`}
                        >
                          <span className={`h-1.5 w-1.5 rounded-full ${CONFIDENCE_META[result.confidence].dot}`} />
                          {CONFIDENCE_META[result.confidence].label}
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1.5 rounded-full border border-rose-400/35 bg-rose-400/10 px-3 py-1 text-xs font-medium text-rose-200">
                          <span className="h-1.5 w-1.5 rounded-full bg-rose-400" />
                          Abstención segura
                        </span>
                      )}

                      {guardrailNote && (
                        <span className="rounded-full border border-amber-400/25 bg-amber-400/10 px-2.5 py-1 font-mono text-[11px] text-amber-200">
                          {guardrailNote}
                        </span>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-zinc-400">
                      <span className="rounded-md bg-zinc-900 px-2 py-0.5">
                        top_{result.retrieved_chunks_count}
                      </span>
                      {result.retrieval_ms != null && (
                        <span className="rounded-md bg-zinc-900 px-2 py-0.5">
                          db {Math.round(result.retrieval_ms)}ms
                        </span>
                      )}
                      {result.llm_ms != null && result.llm_ms > 0 && (
                        <span className="rounded-md bg-zinc-900 px-2 py-0.5">
                          llm {Math.round(result.llm_ms)}ms
                        </span>
                      )}
                      {result.input_tokens != null && (
                        <span className="rounded-md bg-zinc-900 px-2 py-0.5">
                          {result.input_tokens + (result.output_tokens ?? 0)} tok
                        </span>
                      )}
                    </div>
                  </div>

                  {activeQuestion && (
                    <p className="mb-2 text-xs font-medium text-zinc-500">
                      &ldquo;{activeQuestion}&rdquo;
                    </p>
                  )}

                  <p className="whitespace-pre-wrap text-[15px] leading-7 text-zinc-100">
                    {result.answer}
                  </p>

                  {/* Medidor visual de similitud con marca de umbral 62% */}
                  <div className="mt-5 rounded-xl border border-white/[0.06] bg-zinc-900/50 p-3">
                    <div className="mb-1.5 flex items-center justify-between text-[11px]">
                      <span className="text-zinc-400">
                        Similitud coseno máxima (<code className="font-mono text-zinc-300">pgvector</code>)
                      </span>
                      <span className="font-mono font-semibold text-zinc-200">
                        {maxSimPct.toFixed(1)}%{" "}
                        <span className="font-normal text-zinc-500">/ corte {SIMILARITY_THRESHOLD_PCT}%</span>
                      </span>
                    </div>
                    <div className="relative h-2 w-full overflow-hidden rounded-full bg-zinc-800">
                      <div
                        className={`h-full rounded-full transition-all duration-500 ${simBarColor}`}
                        style={{ width: `${maxSimPct}%` }}
                      />
                      <div
                        className="absolute bottom-0 top-0 w-0.5 bg-zinc-100/80"
                        style={{ left: `${SIMILARITY_THRESHOLD_PCT}%` }}
                        title={`Umbral mínimo calibrado: ${SIMILARITY_THRESHOLD_PCT}%`}
                      />
                    </div>
                  </div>
                </article>

                {/* Tarjetas editoriales de citas verificadas */}
                <section className="flex flex-col gap-3">
                  <div className="flex items-center justify-between">
                    <h3 className="text-xs font-semibold uppercase tracking-[0.14em] text-zinc-400">
                      Evidencia citada ({result.citations.length})
                    </h3>
                    {result.request_id && (
                      <span className="font-mono text-[10px] text-zinc-600">
                        trace: {result.request_id.slice(0, 8)}
                      </span>
                    )}
                  </div>

                  {result.citations.length === 0 ? (
                    <div className="rounded-2xl border border-dashed border-white/10 bg-zinc-950/40 p-5 text-center text-xs text-zinc-500">
                      No se emitieron citas porque el sistema se abstuvo de responder sin respaldo documental.
                    </div>
                  ) : (
                    <div className="grid gap-3 md:grid-cols-2">
                      {result.citations.map((cite, idx) => (
                        <article
                          key={cite.chunk_id}
                          className="flex flex-col justify-between rounded-2xl border border-teal-400/20 bg-zinc-950/70 p-4 transition hover:border-teal-400/40"
                        >
                          <div>
                            <div className="flex items-center justify-between gap-2">
                              <span className="truncate text-xs font-semibold text-teal-200">
                                <span className="mr-1.5 inline-flex h-5 w-5 items-center justify-center rounded-md bg-teal-400/15 font-mono text-[10px] text-teal-300">
                                  {idx + 1}
                                </span>
                                {cite.document_name}
                              </span>
                              <span className="shrink-0 rounded-md border border-white/[0.08] bg-zinc-900 px-2 py-0.5 font-mono text-[10px] text-zinc-300">
                                pág. {cite.page_number ?? "—"}
                              </span>
                            </div>
                            <blockquote className="mt-3 border-l-2 border-teal-400/40 pl-3 text-xs leading-relaxed text-zinc-300">
                              &ldquo;{cite.quote}&rdquo;
                            </blockquote>
                          </div>

                          <div className="mt-3 flex items-center justify-between border-t border-white/[0.05] pt-2.5">
                            <span className="font-mono text-[10px] text-zinc-600">
                              chunk {cite.chunk_id.slice(0, 8)}
                            </span>
                            <button
                              type="button"
                              onClick={() => copyQuote(cite.chunk_id, cite.quote)}
                              className="rounded-md px-2 py-0.5 text-[11px] text-zinc-400 transition hover:bg-zinc-800 hover:text-zinc-100"
                            >
                              {copiedId === cite.chunk_id ? "Copiada ✓" : "Copiar cita"}
                            </button>
                          </div>
                        </article>
                      ))}
                    </div>
                  )}
                </section>
              </div>
            ) : (
              /* Estado inicial con arquitectura visual */
              <div className="grid gap-3 rounded-2xl border border-dashed border-white/10 bg-zinc-950/40 p-6 sm:grid-cols-3">
                {[
                  {
                    step: "01",
                    title: "Búsqueda híbrida",
                    desc: "Combina pgvector (semántica) y tsvector en español (códigos y artículos) con RRF.",
                  },
                  {
                    step: "02",
                    title: "Guardrail calibrado",
                    desc: "Bloquea prompt injection y corta preguntas fuera de dominio bajo 62% de similitud.",
                  },
                  {
                    step: "03",
                    title: "Citas verificables",
                    desc: "Cada afirmación cita el chunk_id y la página exacta validados deterministamente.",
                  },
                ].map((item) => (
                  <div
                    key={item.step}
                    className="rounded-xl border border-white/[0.06] bg-zinc-900/40 p-4"
                  >
                    <span className="font-mono text-xs font-semibold text-teal-300">{item.step}</span>
                    <h3 className="mt-1.5 text-sm font-semibold text-zinc-100">{item.title}</h3>
                    <p className="mt-1 text-xs leading-relaxed text-zinc-400">{item.desc}</p>
                  </div>
                ))}
              </div>
            )}

            {/* Historial de sesión (ahorra tokens al revisar preguntas previas) */}
            {history.length > 0 && (
              <section className="rounded-2xl border border-white/[0.06] bg-zinc-950/50 p-4">
                <h3 className="mb-2.5 text-xs font-semibold uppercase tracking-[0.14em] text-zinc-500">
                  Historial reciente de esta sesión
                </h3>
                <div className="flex flex-wrap gap-2">
                  {history.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => {
                        setActiveQuestion(item.question);
                        setQuestion(item.question);
                        setResult(item.response);
                      }}
                      className="inline-flex max-w-full items-center gap-2 rounded-lg border border-white/[0.07] bg-zinc-900/60 px-3 py-1.5 text-left text-xs text-zinc-300 transition hover:border-teal-400/35 hover:text-zinc-100"
                    >
                      <span
                        className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                          item.response.answered ? "bg-teal-400" : "bg-rose-400"
                        }`}
                      />
                      <span className="truncate max-w-[260px]">{item.question}</span>
                      <span className="shrink-0 font-mono text-[10px] text-zinc-500">
                        {(item.response.max_similarity * 100).toFixed(0)}% · {item.timestamp}
                      </span>
                    </button>
                  ))}
                </div>
              </section>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
