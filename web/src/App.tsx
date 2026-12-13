import { Suspense, lazy } from "react";
import type { ReactNode } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { isWorker, useSession } from "./app/session";
import { ConsoleLayout, PageLoading } from "./layouts/ConsoleLayout";
import { FieldLayout } from "./layouts/FieldLayout";
import { SignInPage } from "./pages/SignIn";

const Home = lazy(() => import("./pages/console/Home"));
const Clients = lazy(() => import("./pages/console/Clients"));
const Programmes = lazy(() => import("./pages/console/Programmes"));
const KnowledgeList = lazy(() => import("./pages/console/KnowledgeList"));
const KnowledgeDetail = lazy(() => import("./pages/console/KnowledgeDetail"));
const Sources = lazy(() => import("./pages/console/Sources"));
const Insights = lazy(() => import("./pages/console/Insights"));
const Packages = lazy(() => import("./pages/console/Packages"));
const Integrations = lazy(() => import("./pages/console/Integrations"));
const Practice = lazy(() => import("./pages/console/Practice"));
const ScenarioEditor = lazy(() => import("./pages/console/ScenarioEditor"));
const Catalogue = lazy(() => import("./pages/console/Catalogue"));
const People = lazy(() => import("./pages/console/People"));
const Activity = lazy(() => import("./pages/console/Activity"));
const FieldHome = lazy(() => import("./pages/field/FieldHome"));
const FieldGuide = lazy(() => import("./pages/field/FieldGuide"));
const FieldCourse = lazy(() => import("./pages/field/FieldCourse"));
const FieldPractice = lazy(() => import("./pages/field/FieldPractice"));
const FieldCourseOutline = lazy(() => import("./pages/field/FieldLearn").then((m) => ({ default: m.FieldCourseOutline })));
const FieldStep = lazy(() => import("./pages/field/FieldLearn").then((m) => ({ default: m.FieldStep })));
const FieldCertificate = lazy(() => import("./pages/field/FieldLearn").then((m) => ({ default: m.FieldCertificate })));
const SsoComplete = lazy(() => import("./pages/SsoComplete"));
const OrgSettings = lazy(() => import("./pages/console/OrgSettings"));
const VerifyPage = lazy(() => import("./pages/Verify"));
const Learning = lazy(() => import("./pages/console/Learning"));
const CourseBuilder = lazy(() => import("./pages/console/CourseBuilder"));
const CoursePreview = lazy(() => import("./pages/console/CoursePreview").then((m) => ({ default: m.CoursePreview })));
const StepPreview = lazy(() => import("./pages/console/CoursePreview").then((m) => ({ default: m.StepPreview })));

function Guard({ area, children }: { area: "console" | "field"; children: ReactNode }) {
  const { user, ready } = useSession();
  if (!ready) return <PageLoading />;
  if (!user) return <Navigate to="/signin" replace />;
  const worker = isWorker(user);
  if (area === "console" && worker) return <Navigate to="/field" replace />;
  if (area === "field" && !worker) return <Navigate to="/" replace />;
  return <>{children}</>;
}

export function App() {
  return (
    <Suspense fallback={<PageLoading />}>
      <Routes>
        <Route path="/signin" element={<SignInPage />} />
        <Route path="/verify/:code" element={<VerifyPage />} />
        <Route path="/sso/complete" element={<SsoComplete />} />
        <Route
          path="/field"
          element={
            <Guard area="field">
              <FieldLayout />
            </Guard>
          }
        >
          <Route index element={<FieldHome />} />
          <Route path="guide" element={<FieldGuide />} />
          <Route path="course" element={<FieldCourse />} />
          <Route path="course/:courseId" element={<FieldCourseOutline />} />
          <Route path="course/:courseId/:itemId" element={<FieldStep />} />
          <Route path="certificate/:id" element={<FieldCertificate />} />
          <Route path="practice" element={<FieldPractice />} />
        </Route>
        <Route
          path="/"
          element={
            <Guard area="console">
              <ConsoleLayout />
            </Guard>
          }
        >
          <Route index element={<Home />} />
          <Route path="clients" element={<Clients />} />
          <Route path="people" element={<People />} />
          <Route path="catalogue" element={<Catalogue />} />
          <Route path="settings" element={<OrgSettings />} />
          <Route path="practice" element={<Practice />} />
          <Route path="practice/new" element={<ScenarioEditor />} />
          <Route path="practice/:id" element={<ScenarioEditor />} />
          <Route path="learning" element={<Learning />} />
          <Route path="learning/:courseId" element={<CourseBuilder />} />
          <Route path="learning/:courseId/preview" element={<CoursePreview />} />
          <Route path="learning/:courseId/preview/:itemId" element={<StepPreview />} />
          <Route path="programmes" element={<Programmes />} />
          <Route path="knowledge" element={<KnowledgeList />} />
          <Route path="knowledge/:versionId" element={<KnowledgeDetail />} />
          <Route path="sources" element={<Sources />} />
          <Route path="insights" element={<Insights />} />
          <Route path="packages" element={<Packages />} />
          <Route path="integrations" element={<Integrations />} />
          <Route path="activity" element={<Activity />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Suspense>
  );
}
