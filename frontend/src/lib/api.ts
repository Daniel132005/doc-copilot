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
      "El servicio no está disponible en este momento. Por favor, intenta de nuevo en unos instantes.",
    );
  }
}

async function handleJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    if (res.status === 429) {
      throw new Error(
        "Has alcanzado el límite temporal de consultas. Espera unos segundos e intenta de nuevo.",
      );
    }
    if (res.status === 413) {
      throw new Error("El archivo supera el tamaño máximo permitido de 10 MB.");
    }
    if (res.status >= 500) {
      throw new Error(
        "El servicio tuvo un problema temporal al procesar tu solicitud. Intenta nuevamente.",
      );
    }
    let detail = "No se pudo completar la solicitud. Verifica los datos e intenta de nuevo.";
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
  onStep?.("1/3 Preparando carga segura...");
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

  onStep?.("2/3 Subiendo documento al almacenamiento...");
  let putRes: Response;
  try {
    putRes = await fetch(presign.upload_url, {
      method: "PUT",
      headers: { "Content-Type": "application/pdf" },
      body: file,
    });
  } catch {
    throw new Error(
      "No fue posible subir el archivo en este momento. Intenta nuevamente en unos segundos.",
    );
  }
  if (!putRes.ok) {
    throw new Error("No se pudo completar la carga del archivo. Intenta nuevamente.");
  }

  onStep?.("3/3 Indexando contenido del documento...");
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
