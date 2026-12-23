import { HazardCard } from "@/design/HazardCard";
import { Button, Check, Notice, Page, Panel, SelectField, TextField } from "@/design/ui";
import { useI18n } from "@/lib/i18n";

/** Every shared part in one place, for reviewers and for the accessibility tests. */
export function Component() {
  const { t } = useI18n();
  return (
    <Page title={t("design.title")}>
      <Panel title="Hazard cards">
        <p>Sample wording for layout only. It is not approved guidance, and the translations need native review.</p>
        <HazardCard kind="danger" language="en">
          Stop the conveyor and lock the switch at <bdi>LOTO-07</bdi> before you reach in.
        </HazardCard>
        <HazardCard kind="warning" language="kn">
          ಯಂತ್ರವನ್ನು ಮುಟ್ಟುವ ಮೊದಲು <bdi>LOTO-07</bdi> ಸ್ವಿಚ್ ಆಫ್ ಮಾಡಿ.
        </HazardCard>
        <HazardCard kind="mandatory" language="ta">
          இந்தப் பகுதியில் பாதுகாப்புக் கண்ணாடி அணியவும்.
        </HazardCard>
        <HazardCard kind="prohibited" language="ar">
          لا تشغّل الآلة إذا كان الواقي مفتوحًا. الرمز <bdi>E-114</bdi>.
        </HazardCard>
        <HazardCard kind="safe" language="hi">
          पैनल बंद है और ताला लगा है।
        </HazardCard>
      </Panel>
      <Panel title="Controls">
        <div className="flex flex-wrap gap-2">
          <Button kind="primary">Save changes</Button>
          <Button>Cancel</Button>
          <Button kind="danger">Withdraw</Button>
          <Button disabled>Not available</Button>
        </div>
        <TextField label="Text" hint="A hint explains what to type." />
        <TextField label="With a problem" error="Say what is wrong and how to fix it." defaultValue="x" />
        <SelectField label="Choice">
          <option>First</option>
          <option>Second</option>
        </SelectField>
        <Check label="Tick box" />
        <Notice>Information</Notice>
        <Notice kind="done">Changes saved</Notice>
        <Notice kind="error">The file did not arrive completely. Try again.</Notice>
      </Panel>
    </Page>
  );
}
