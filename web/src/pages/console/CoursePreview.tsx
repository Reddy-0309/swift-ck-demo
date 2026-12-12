import { Link, useParams } from "react-router-dom";
import { Notice } from "../../ui/kit";
import { CourseOutline } from "../../ui/learn/CourseOutline";
import { StepPlayer } from "../../ui/learn/StepPlayer";

function Frame({ courseId, children }: { courseId: string; children: React.ReactNode }) {
  return (
    <div className="page">
      <Notice>
        You are previewing this course as a learner. Your results are not counted in reports.{" "}
        <Link to={`/learning/${courseId}`}>Back to the course editor</Link>
      </Notice>
      <div className="lx-preview">{children}</div>
    </div>
  );
}

export function CoursePreview() {
  const { courseId = "" } = useParams();
  return (
    <Frame courseId={courseId}>
      <CourseOutline courseId={courseId} base={`/learning/${courseId}/preview`} backTo={`/learning/${courseId}`} />
    </Frame>
  );
}

export function StepPreview() {
  const { courseId = "", itemId = "" } = useParams();
  return (
    <Frame courseId={courseId}>
      <StepPlayer courseId={courseId} itemId={itemId} base={`/learning/${courseId}/preview`} />
    </Frame>
  );
}
