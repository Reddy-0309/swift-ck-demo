import { Tag } from "@/design/ui";
import { named, type Block } from "@/lib/content";
import { useI18n } from "@/lib/i18n";

/** Where a block comes from, and whether its numbers still agree with that passage. */
export function BlockFacts({ block }: { block: Block }) {
  const { t } = useI18n();
  return (
    <div className="grid gap-1 text-sm">
      <p>
        <Tag kind={block.origin === "extracted" ? "plain" : "strong"}>{named(t, "origin", block.origin)}</Tag>
      </p>
      {block.differs.length > 0 && (
        <p className="font-semibold text-danger">{t("version.differs", { values: block.differs.join(", ") })}</p>
      )}
      {block.doubt && <p className="font-semibold">{block.doubt}</p>}
    </div>
  );
}
