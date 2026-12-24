import { HazardCard } from "@/design/HazardCard";
import { Isolated } from "@/features/knowledge/parts";
import type { Schemas } from "@/lib/api";
import { direction, isLanguage } from "@/lib/i18n";

export function Lesson({ parts, language }: { parts: Schemas["LessonPart"][]; language: string }) {
  const words = (text: string) => <Isolated text={text} language={language} />;
  return (
    <div lang={language} dir={direction(language)} className="grid max-w-prose gap-4">
      {parts.map((p, i) => {
        if (p.type === "heading") return <h2 key={i}>{words(p.text)}</h2>;
        if (p.type === "list") {
          return (
            <div key={i}>
              {p.text && <p>{words(p.text)}</p>}
              <ul className="ms-6 list-disc">
                {p.items.map((x, j) => (
                  <li key={j}>{words(x)}</li>
                ))}
              </ul>
            </div>
          );
        }
        if (p.type === "warning") {
          return (
            <HazardCard key={i} kind="warning" language={isLanguage(language) ? language : "en"} textLanguage={language}>
              <p>{words(p.text)}</p>
            </HazardCard>
          );
        }
        if (p.type === "image" && p.image) return <img key={i} src={p.image} alt={p.text} className="h-auto max-w-full rounded-md" />;
        return (
          <p key={i} className={p.type === "note" ? "border-s-4 border-control ps-3" : undefined}>
            {words(p.text)}
          </p>
        );
      })}
    </div>
  );
}
