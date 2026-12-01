import { useEffect, useState } from "react";
import { fetchBlob } from "../lib/api";

/** A protected file as an object URL, loaded with the user's credentials and released on unmount. */
export function useBlobUrl(path: string | null): { url: string | null; error: boolean } {
  const [state, setState] = useState<{ url: string | null; error: boolean }>({ url: null, error: false });
  useEffect(() => {
    if (!path) return;
    let revoked: string | null = null;
    let cancelled = false;
    fetchBlob(path)
      .then(({ url }) => {
        if (cancelled) URL.revokeObjectURL(url);
        else {
          revoked = url;
          setState({ url, error: false });
        }
      })
      .catch(() => !cancelled && setState({ url: null, error: true }));
    return () => {
      cancelled = true;
      if (revoked) URL.revokeObjectURL(revoked);
    };
  }, [path]);
  return state;
}
