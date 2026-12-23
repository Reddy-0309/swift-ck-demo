import { ApiError, client, unwrap } from "./api";

type Kind = "document" | "image" | "template" | "audio" | "package" | "video" | "work";
const wait = (ms: number) => new Promise((done) => setTimeout(done, ms));

async function sha256(data: ArrayBuffer): Promise<string> {
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", data));
  return Array.from(digest, (b) => b.toString(16).padStart(2, "0")).join("");
}

/** Send a file straight to storage, then wait until the service has checked it. Returns its id. */
export async function upload(kind: Kind, file: File): Promise<string> {
  const body = { kind, filename: file.name, size: file.size, sha256: await sha256(await file.arrayBuffer()) };
  const started = await unwrap(client.POST("/api/uploads", { body }));
  const etags: string[] = [];
  for (const [i, url] of started.urls.entries()) {
    const part = file.slice(i * started.part_size, (i + 1) * started.part_size);
    const sent = await fetch(url, { method: "PUT", body: part }).catch(() => null);
    const etag = sent?.ok ? sent.headers.get("etag") : null;
    if (!etag) throw new ApiError("upload_failed", "The file did not arrive completely. Try again.", 0, "");
    etags.push(etag);
  }
  const params = { path: { upload_id: started.upload.id } };
  await unwrap(client.POST("/api/uploads/{upload_id}/complete", { params, body: { etags } }));
  for (let tries = 0; tries < 120; tries++) {
    const now = await unwrap(client.GET("/api/uploads/{upload_id}", { params }));
    if (now.status === "ready") return now.id;
    if (now.status === "rejected") {
      throw new ApiError("upload_rejected", `This file was refused: ${(now.reason ?? "unknown").replaceAll("_", " ")}.`, 0, "");
    }
    await wait(tries < 10 ? 500 : 1500);
  }
  throw new ApiError("upload_slow", "The check is taking too long. Try again in a few minutes.", 0, "");
}
