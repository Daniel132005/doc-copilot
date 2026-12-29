export type DocumentCategory = "normativa" | "runbooks";

export interface HealthResponse {
  status: "ok" | "degraded";
  service: string;
  database_connected: boolean;
  pgvector_version: string | null;
  storage_mode: "local" | "s3";
}

export interface PresignResponse {
  document_id: string;
  s3_key: string;
  upload_url: string;
  expires_in_seconds: number;
  status: string;
}

export interface DocumentItem {
  id: string;
  filename: string;
  category: DocumentCategory;
  status: "pending" | "processing" | "ready" | "failed";
  page_count: number | null;
  chunk_count: number;
  error_message: string | null;
  created_at: string;
}

export interface Citation {
  chunk_id: string;
  document_name: string;
  page_number: number | null;
  quote: string;
}

export interface AskResponse {
  answered: boolean;
  answer: string;
  citations: Citation[];
  confidence: "high" | "medium" | "low";
  retrieved_chunks_count: number;
  max_similarity: number;
  request_id?: string | null;
  retrieval_ms?: number | null;
  llm_ms?: number | null;
  input_tokens?: number | null;
  output_tokens?: number | null;
  guardrail_reason?: string | null;
}

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function safeFetch(input: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(input, init);
  } catch {
    throw new Error(
      `No se pudo conectar con la API (${API_BASE}). Verifica que el backend esté encendido.`,
    );
  }
}

async function handleJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `Error HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (body?.detail) detail = String(body.detail);
    } catch {
      // mantener mensaje genérico
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export async function fetchHealth(): Promise<HealthResponse> {
  const res = await safeFetch(`${API_BASE}/health`, { cache: "no-store" });
  return handleJson<HealthResponse>(res);
}

export async function fetchDocuments(category: DocumentCategory): Promise<DocumentItem[]> {
  const res = await safeFetch(`${API_BASE}/documents?category=${category}`, { cache: "no-store" });
  return handleJson<DocumentItem[]>(res);
}

export async function uploadPdf(
  file: File,
  category: DocumentCategory,
): Promise<DocumentItem> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("category", category);

  const res = await safeFetch(`${API_BASE}/documents/upload`, {
    method: "POST",
    body: formData,
  });
  return handleJson<DocumentItem>(res);
}

export async function uploadPdfViaS3Presign(
  file: File,
  category: DocumentCategory,
  onStep?: (label: string) => void,
): Promise<DocumentItem> {
  onStep?.("1/3 Solicitando Presigned URL a FastAPI...");
  const presignRes = await safeFetch(`${API_BASE}/documents/presign`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      filename: file.name,
      category,
      content_type: "application/pdf",
      size_bytes: file.size,
    }),
  });
  const presign = await handleJson<PresignResponse>(presignRes);

  onStep?.("2/3 Subiendo PDF directo a S3 (LocalStack)...");
  let putRes: Response;
  try {
    putRes = await fetch(presign.upload_url, {
      method: "PUT",
      headers: { "Content-Type": "application/pdf" },
      body: file,
    });
  } catch {
    throw new Error(
      "No se pudo conectar con S3 (LocalStack). Verifica que el contenedor doc-copilot-localstack esté encendido.",
    );
  }
  if (!putRes.ok) {
    throw new Error(`Error subiendo PDF directo a S3 (HTTP ${putRes.status})`);
  }

  onStep?.("3/3 Indexando desde S3 (chunking + Gemini embeddings)...");
  const ingestRes = await safeFetch(`${API_BASE}/documents/${presign.document_id}/ingest`, {
    method: "POST",
  });
  return handleJson<DocumentItem>(ingestRes);
}

export async function deleteDocumentById(id: string): Promise<void> {
  const res = await safeFetch(`${API_BASE}/documents/${id}`, { method: "DELETE" });
  if (!res.ok && res.status !== 204) {
    throw new Error(`No se pudo eliminar el documento (HTTP ${res.status})`);
  }
}

export async function askCopilot(
  question: string,
  category: DocumentCategory,
): Promise<AskResponse> {
  const res = await safeFetch(`${API_BASE}/ask`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, category }),
  });
  return handleJson<AskResponse>(res);
}
