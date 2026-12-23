import { create } from "qrcode";
import { useMemo } from "react";

/** Drawn as one path in the page: no image request, and nothing sent to a QR service. */
export function QrCode({ text, label, className = "size-52" }: { text: string; label: string; className?: string }) {
  const { size, path } = useMemo(() => {
    const { modules } = create(text, { errorCorrectionLevel: "M" });
    let d = "";
    for (let y = 0; y < modules.size; y++) {
      for (let x = 0; x < modules.size; x++) if (modules.get(y, x)) d += `M${x} ${y}h1v1h-1z`;
    }
    return { size: modules.size, path: d };
  }, [text]);
  return (
    <svg role="img" aria-label={label} viewBox={`-4 -4 ${size + 8} ${size + 8}`} className={`bg-white ${className}`} shapeRendering="crispEdges">
      <path d={path} fill="#000" />
    </svg>
  );
}
