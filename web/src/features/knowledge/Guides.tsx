import { useState } from "react";
import { Link } from "react-router";
import { ErrorNotice, Loading, Notice, Page, Panel, SelectField, Table, Tag } from "@/design/ui";
import { useI18n } from "@/lib/i18n";
import { useGuides } from "./data";
import { In, LanguageName, RiskTag, StateTag } from "./parts";

export function Component() {
  const { t } = useI18n();
  const [filter, setFilter] = useState("");
  const list = useGuides();
  const rows = list.data?.filter((g) =>
    filter === "changed" ? g.source_changed : filter === "open" ? ["draft", "in_review"].includes(g.latest.state) : true,
  );
  return (
    <Page title={t("guides.title")}>
      <Panel>
        {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
        {list.isPending && <Loading />}
        {list.data?.length === 0 && (
          <Notice>
            {t("guides.none")} <Link to="/documents">{t("docs.title")}</Link>
          </Notice>
        )}
        {list.data && list.data.length > 0 && rows && (
          <>
            <div className="sm:max-w-xs">
              <SelectField label={t("guides.filter")} value={filter} onChange={(e) => setFilter(e.target.value)}>
                <option value="">{t("guides.all")}</option>
                <option value="changed">{t("guides.onlyChanged")}</option>
                <option value="open">{t("guides.onlyOpen")}</option>
              </SelectField>
            </div>
            <Table
              caption={t("guides.title")}
              rows={rows}
              rowKey={(g) => g.id}
              columns={[
                {
                  label: t("guides.name"),
                  cell: (g) => (
                    <>
                      <Link to={`/versions/${g.latest.id}`}>
                        <In language={g.latest.language}>{g.latest.title}</In>
                      </Link>
                      {g.source_changed && (
                        <span className="mt-1 block">
                          <Tag kind="bad">{t("guides.changed")}</Tag>
                        </span>
                      )}
                    </>
                  ),
                },
                {
                  label: t("guides.state"),
                  cell: (g) => (
                    <>
                      <StateTag state={g.latest.state} /> {g.latest.number}
                    </>
                  ),
                },
                { label: t("version.risk"), cell: (g) => <RiskTag risk={g.latest.risk} /> },
                { label: t("guides.live"), cell: (g) => (g.published ? t("guides.version", { number: g.published.number }) : t("studio.none")) },
                {
                  label: t("guides.languages"),
                  cell: (g) =>
                    g.languages.length === 0
                      ? t("studio.none")
                      : g.languages.map((code, i) => (
                          <span key={code}>
                            {i > 0 && ", "}
                            <LanguageName code={code} />
                          </span>
                        )),
                },
              ]}
            />
          </>
        )}
      </Panel>
    </Page>
  );
}
