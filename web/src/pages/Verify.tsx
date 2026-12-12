import { Link, useParams } from "react-router-dom";
import { BrandGlyph } from "../ui/Brand";
import { CertificateView } from "../ui/learn/Certificate";

/** Public page: anyone with a certificate's code can check it. No sign-in. */
export default function VerifyPage() {
  const { code = "" } = useParams();
  return (
    <div className="lx-verify">
      <header>
        <span className="brand-mark">
          <BrandGlyph size={16} />
        </span>
        <strong>Swift Knowledge</strong>
        <Link to="/signin">Sign in</Link>
      </header>
      <CertificateView code={code} verified />
    </div>
  );
}
