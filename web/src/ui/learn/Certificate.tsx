import { api } from "../../lib/api";
import { certLabel, type Certificate } from "../../lib/lms";
import { useQuery } from "../../lib/useApi";
import { BrandGlyph } from "../Brand";
import { Icon } from "../icons";
import { Button, ErrorNotice, formatDate } from "../kit";

/** A printable certificate with a code anyone can check. */
export function CertificateView({ id, code, verified }: { id?: string; code?: string; verified?: boolean }) {
  const cert = useQuery(
    () => (code ? api.get<Certificate & { valid: boolean }>(`/lms/verify/${encodeURIComponent(code)}`) : api.get<Certificate>(`/learn/certificates/${id}`)),
    [id, code],
  );
  const c = cert.data;
  const expiry = c ? certLabel(c.state, c.expires_at) : null;
  const lapsed = c?.state === "expired";
  const brand = (c as (Certificate & { brand?: { colour: string; logo: string | null } | null }) | null)?.brand;
  return (
    <div className="lx-cert-wrap">
      <ErrorNotice error={cert.error} />
      {c && (
        <>
          {verified && !lapsed && (
            <p className="lx-verified">
              <Icon name="check" size={16} /> This certificate is genuine.
            </p>
          )}
          {verified && lapsed && (
            <p className="lx-verified lapsed" role="status">
              <Icon name="history" size={16} /> This certificate is genuine but has expired. The holder needs to renew it.
            </p>
          )}
          <article className="lx-cert" aria-label="Certificate of completion" style={brand?.colour ? ({ "--cert-accent": brand.colour } as React.CSSProperties) : undefined}>
            {brand?.logo ? (
              <img className="lx-cert-logo" src={brand.logo} alt={`${c.org_name} logo`} />
            ) : (
              <span className="brand-mark">
                <BrandGlyph size={20} />
              </span>
            )}
            <p className="kicker">{c.org_name}</p>
            <h1>Certificate of completion</h1>
            <p>This certifies that</p>
            <p className="who">{c.holder_name.replace(/\s*\(.*\)/, "")}</p>
            <p>has completed</p>
            <p className="what">{c.course_title}</p>
            <dl>
              <div>
                <dt>Issued</dt>
                <dd>{formatDate(c.issued_at, false)}</dd>
              </div>
              {c.score !== null && (
                <div>
                  <dt>Score</dt>
                  <dd>{Math.round(c.score)}%</dd>
                </div>
              )}
              {c.expires_at && (
                <div>
                  <dt>{lapsed ? "Expired" : "Valid until"}</dt>
                  <dd>{formatDate(c.expires_at, false)}</dd>
                </div>
              )}
              <div>
                <dt>Number</dt>
                <dd className="num">{c.number}</dd>
              </div>
            </dl>
            {expiry && <p className="sr-only">{expiry}</p>}
            <p className="small muted">
              Check this certificate at {window.location.origin}/verify/{c.verify_code}
            </p>
          </article>
          {!verified && (
            <div className="row no-print" style={{ justifyContent: "center" }}>
              <Button variant="secondary" icon="download" onClick={() => window.print()}>
                Print or save as PDF
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
