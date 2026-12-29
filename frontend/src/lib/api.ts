export type DocumentCategory = "normativa" | "runbooks";

export interface HealthResponse {
  status: "ok" | "degraded";
  service: string;
  database_connected: boolean;
  pgvector_version: string | null;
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
}

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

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
  const res = await fetch(`${API_BASE}/health`, { cache: "no-store" });
  return handleJson<HealthResponse>(res);
}

export async function fetchDocuments(category: DocumentCategory): Promise<DocumentItem[]> {
  const res = await fetch(`${API_BASE}/documents?category=${category}`, { cache: "no-store" });
  return handleJson<DocumentItem[]>(res);
}

export async function uploadPdf(
  file: File,
  category: DocumentCategory,
): Promise<DocumentItem> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("category", category);

  const res = await fetch(`${API_BASE}/documents/upload`, {
    method: "POST",
    body: formData,
  });
  return handleJson<DocumentItem>(res);
}

export async function deleteDocumentById(id: string): Promise<void> {
  const res = await fetch(`${API_BASE}/documents/${id}`, { method: "DELETE" });
  if (!res.ok && res.status !== 204) {
    throw new Error(`No se pudo eliminar el documento (HTTP ${res.status})`);
  }
}

export async function askCopilot(
  question: string,
  category: DocumentCategory,
): Promise<AskResponse> {
  const res = await fetch(`${API_BASE}/ask`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, category }),
  });
  return handleJson<AskResponse>(res);
}
