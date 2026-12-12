import { useParams } from "react-router-dom";
import { CertificateView } from "../../ui/learn/Certificate";
import { CourseOutline } from "../../ui/learn/CourseOutline";
import { StepPlayer } from "../../ui/learn/StepPlayer";

const guideHref = (task: string) => `/field/guide?task=${encodeURIComponent(task)}`;
const certificateHref = (id: string) => `/field/certificate/${id}`;

export function FieldCourseOutline() {
  const { courseId = "" } = useParams();
  return <CourseOutline courseId={courseId} base={`/field/course/${courseId}`} backTo="/field/course" guideHref={guideHref} certificateHref={certificateHref} />;
}

export function FieldStep() {
  const { courseId = "", itemId = "" } = useParams();
  return <StepPlayer courseId={courseId} itemId={itemId} base={`/field/course/${courseId}`} guideHref={guideHref} certificateHref={certificateHref} />;
}

export function FieldCertificate() {
  const { id = "" } = useParams();
  return <CertificateView id={id} />;
}
