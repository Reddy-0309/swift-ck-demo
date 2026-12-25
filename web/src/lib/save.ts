/** This month and the ones before it, as "2026-12". */
export function lastMonths(count = 12): string[] {
  const now = new Date();
  return Array.from({ length: count }, (_, n) => new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - n, 1)).toISOString().slice(0, 7));
}

/** Hands a file that the service made to the browser as a download. */
export function save(name: string, blob: Blob) {
  const url = URL.createObjectURL(blob);
  const link = Object.assign(document.createElement("a"), { href: url, download: name });
  link.click();
  URL.revokeObjectURL(url);
}
