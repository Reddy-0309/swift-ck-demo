import { useEffect } from "react";

/**
 * The colours a client may choose. Both carry white text and stand on white at 4.5:1 or more; the
 * service refuses others. Safety colours are not here on purpose: they mean the same everywhere.
 */
export function useLook(brand: string | undefined, accent: string | undefined) {
  useEffect(() => {
    const { style } = document.documentElement;
    if (brand) style.setProperty("--brand", brand);
    if (accent ?? brand) style.setProperty("--accent", accent ?? brand ?? "");
    return () => {
      style.removeProperty("--brand");
      style.removeProperty("--accent");
    };
  }, [brand, accent]);
}
