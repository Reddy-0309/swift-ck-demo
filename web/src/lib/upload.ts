// Sends a large file to the API in pieces, so it fits inside a serverless request and can show progress.

import { ApiError, api, putBytes } from "./api";

interface Started {
  id: string;
  chunks: number;
  chunk_bytes: number;
}

export type Purpose = "package" | "video";

/** The pieces a file of this size will be sent in. */
export function chunkPlan(size: number, chunkBytes: number): { index: number; start: number; end: number }[] {
  const out: { index: number; start: number; end: number }[] = [];
  for (let start = 0, index = 0; start < size; start += chunkBytes, index++) out.push({ index, start, end: Math.min(start + chunkBytes, size) });
  return out;
}

async function sendPiece(path: string, body: Blob): Promise<void> {
  let last: unknown;
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      await putBytes(path, body);
      return;
    } catch (e) {
      last = e;
      if (e instanceof ApiError && e.status > 0 && e.status < 500) break; // a refusal will not change on retry
      await new Promise((r) => setTimeout(r, 600 * (attempt + 1)));
    }
  }
  if (last instanceof ApiError && last.status >= 400 && last.status < 500) throw last;
  throw new Error("The connection dropped part-way. Check your connection and try again.");
}

/**
 * Upload `file` in pieces, then attach it to the course.
 */
export async function uploadInPieces<T>(opts: {
  file: File;
  purpose: Purpose;
  courseId: string;
  title: string;
  minutes: number;
  onProgress: (fraction: number) => void;
  signal?: AbortSignal;
}): Promise<T> {
  const { file, purpose, courseId, title, minutes, onProgress, signal } = opts;
  const started = await api.post<Started>("/lms/uploads", { filename: file.name, size: file.size, purpose });
  const plan = chunkPlan(file.size, started.chunk_bytes);
  onProgress(0);
  for (const p of plan) {
    if (signal?.aborted) throw new Error("Upload cancelled");
    await sendPiece(`/lms/uploads/${started.id}/chunks/${p.index}`, file.slice(p.start, p.end));
    onProgress(p.end / file.size);
  }
  return api.post<T>(`/lms/uploads/${started.id}/finish`, { course_id: courseId, title, minutes });
}
