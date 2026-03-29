import type { Artifact, ArtifactVersion, AttachmentRecord, Brand, BrandAsset, BrandDiscoveryResult, Message, MemoryHint, SendMessageRequest, Thread } from "./types";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
const API_PREFIX = `${API_BASE_URL}/v1`;

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_PREFIX}${path}`, {
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {})
    },
    ...init,
    cache: "no-store"
  });

  if (!response.ok) {
    const message = await response.text();
    throw new Error(message || `Request failed: ${response.status}`);
  }

  return (await response.json()) as T;
}

export async function getThreads(userId: string): Promise<Thread[]> {
  const params = new URLSearchParams({ user_id: userId });
  return request<Thread[]>(`/chat/threads?${params.toString()}`);
}

export async function getThread(threadId: string): Promise<{ id: string; title: string | null; messages?: Message[] }> {
  const [thread, memory] = await Promise.all([
    request<{ id: string; title: string | null }>(`/chat/thread/${threadId}`),
    fetch(`${API_PREFIX}/memory/thread/${threadId}`, { cache: "no-store" }).then(async (response) => {
      if (response.status === 404) {
        return { messages: [] as Message[] };
      }
      if (!response.ok) {
        const message = await response.text();
        throw new Error(message || `Request failed: ${response.status}`);
      }
      return (await response.json()) as { messages: Message[] };
    })
  ]);

  return {
    ...thread,
    messages: memory.messages
  };
}

export async function createThread(payload: { user_id: string; brand_id: string; title?: string | null }): Promise<Thread> {
  return request("/chat/thread/create", {
    method: "POST",
    body: JSON.stringify(payload)
  });
}

export async function renameThread(threadId: string, title: string): Promise<Thread> {
  return request(`/chat/thread/${threadId}/rename`, {
    method: "POST",
    body: JSON.stringify({ title })
  });
}

export async function deleteThread(threadId: string): Promise<Thread> {
  return request(`/chat/thread/${threadId}`, {
    method: "DELETE"
  });
}

export async function sendMessage(payload: SendMessageRequest): Promise<{ user_message: Message; assistant_message: Message; context?: unknown }> {
  return request("/chat/send", {
    method: "POST",
    body: JSON.stringify(payload)
  });
}

export async function uploadAttachments(payload: {
  user_id: string;
  brand_id?: string | null;
  conversation_id?: string | null;
  files: File[];
}): Promise<AttachmentRecord[]> {
  const formData = new FormData();
  formData.append("user_id", payload.user_id);
  if (payload.brand_id) {
    formData.append("brand_id", payload.brand_id);
  }
  if (payload.conversation_id) {
    formData.append("conversation_id", payload.conversation_id);
  }
  for (const file of payload.files.slice(0, 4)) {
    formData.append("files", file, file.name);
  }

  const response = await fetch(`${API_PREFIX}/chat/attachments`, {
    method: "POST",
    body: formData,
    cache: "no-store"
  });

  if (!response.ok) {
    const message = await response.text();
    throw new Error(message || `Request failed: ${response.status}`);
  }

  return (await response.json()) as AttachmentRecord[];
}

export type StreamChunk =
  | { type: "assistant.delta"; delta: string }
  | { type: "assistant.final"; message: Message }
  | { type: "memory.hint"; hint: string }
  | { type: "artifact.ready"; artifact: Artifact; job?: unknown };

export async function* sendMessageStream(payload: SendMessageRequest): AsyncGenerator<StreamChunk, { user_message: Message; assistant_message: Message; context?: unknown }, void> {
  const response = await fetch(`${API_PREFIX}/chat/send`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream, application/json"
    },
    body: JSON.stringify(payload),
    cache: "no-store"
  });

  if (!response.ok) {
    const message = await response.text();
    throw new Error(message || `Request failed: ${response.status}`);
  }

  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("text/event-stream") && response.body) {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split("\n\n");
      buffer = parts.pop() || "";

      for (const part of parts) {
        const line = part
          .split("\n")
          .map((segment) => segment.trim())
          .find((segment) => segment.startsWith("data:"));
        if (!line) continue;
        const payloadText = line.slice(5).trim();
        if (!payloadText) continue;
        const parsed = JSON.parse(payloadText) as StreamChunk;
        yield parsed;
      }
    }
  } else {
    const json = (await response.json()) as { user_message: Message; assistant_message: Message; context?: unknown; artifact?: Artifact; job?: unknown };
    if (json.artifact) {
      yield { type: "artifact.ready", artifact: json.artifact, job: json.job };
    }
    yield { type: "assistant.final", message: json.assistant_message };
    return json;
  }
  return undefined as any;
}

export async function getMemory(threadId: string): Promise<{ summaries: unknown[]; messages: Message[] }> {
  return request(`/memory/thread/${threadId}`);
}

export async function getPreferences(userId: string): Promise<unknown[]> {
  const params = new URLSearchParams({ user_id: userId });
  return request(`/memory/preferences?${params.toString()}`);
}

export async function generateArtifact(kind: "poster" | "ppt" | "article" | "script" | "video", payload: Record<string, unknown>): Promise<{ artifact: Artifact; job: unknown }> {
  return request(`/generate/${kind}`, {
    method: "POST",
    body: JSON.stringify(payload)
  });
}

export async function reviseArtifact(artifactId: string, instruction: string): Promise<Artifact> {
  return request(`/artifacts/${artifactId}/revise`, {
    method: "POST",
    body: JSON.stringify({ instruction })
  });
}

export async function getArtifact(artifactId: string): Promise<Artifact> {
  return request(`/artifacts/${artifactId}`);
}

export async function getArtifactVersions(artifactId: string): Promise<ArtifactVersion[]> {
  return request(`/artifacts/${artifactId}/versions`);
}

export function getArtifactDownloadUrl(artifactId: string): string {
  return `${API_PREFIX}/artifacts/${artifactId}/download`;
}

export async function downloadArtifactFile(artifactId: string, filename?: string): Promise<void> {
  const response = await fetch(getArtifactDownloadUrl(artifactId), {
    method: "GET",
    cache: "no-store"
  });
  if (!response.ok) {
    const message = await response.text();
    throw new Error(message || `Request failed: ${response.status}`);
  }
  const blob = await response.blob();
  const blobUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = blobUrl;
  link.download = filename || `${artifactId}.bin`;
  link.rel = "noopener";
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(blobUrl), 1000);
}

export async function runResearch(payload: { user_id: string; brand_id: string; conversation_id: string; query_text: string; force_refresh?: boolean }) {
  return request<{ run: unknown; job: unknown; cached: boolean }>("/research/run", {
    method: "POST",
    body: JSON.stringify(payload)
  });
}

export async function getThreadsForBrand(brandId: string, userId: string) {
  const threads = await getThreads(userId);
  return threads.filter((thread) => thread.brand_id === brandId);
}

export async function getBrands(): Promise<Brand[]> {
  return request<Brand[]>("/admin/brands");
}

export async function getBrandAssets(brandId: string): Promise<BrandAsset[]> {
  return request<BrandAsset[]>(`/admin/brands/${brandId}/assets`);
}

export async function updateBrand(
  brandId: string,
  payload: Partial<{
    name: string;
    description: string;
    primary_color: string;
    secondary_color: string;
    logo_placeholder: string;
    voice_tone: string;
    default_language: string;
    contact_info: Record<string, unknown>;
  }>
): Promise<Brand> {
  return request<Brand>(`/admin/brands/${brandId}`, {
    method: "PATCH",
    body: JSON.stringify(payload)
  });
}

export async function uploadBrandAsset(payload: { brandId: string; assetType: "logo" | "qr" | "reference" | "social"; file: File }): Promise<BrandAsset> {
  const formData = new FormData();
  formData.append("asset_type", payload.assetType);
  formData.append("file", payload.file, payload.file.name);

  const response = await fetch(`${API_PREFIX}/admin/brands/${payload.brandId}/assets`, {
    method: "POST",
    body: formData,
    cache: "no-store"
  });

  if (!response.ok) {
    const message = await response.text();
    throw new Error(message || `Request failed: ${response.status}`);
  }

  return (await response.json()) as BrandAsset;
}

export async function discoverBrandProfile(payload: {
  brandId: string;
  websiteUrl?: string | null;
  persist?: boolean;
}): Promise<BrandDiscoveryResult> {
  return request<BrandDiscoveryResult>(`/admin/brands/${payload.brandId}/discover`, {
    method: "POST",
    body: JSON.stringify({
      website_url: payload.websiteUrl || null,
      persist: payload.persist ?? true
    })
  });
}

export function buildMemoryHint(preference: MemoryHint | null): string | null {
  if (!preference) return null;
  return `Using your preference: ${preference.value}`;
}
