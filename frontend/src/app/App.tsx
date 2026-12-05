import { Route, Routes } from "react-router-dom";
import { AuthProvider } from "../auth/AuthContext";
import { RequireAuth } from "../auth/RequireAuth";
import { AppShell } from "./AppShell";
import { LandingPage } from "../features/landing/LandingPage";
import { LoginPage } from "../features/landing/LoginPage";
import { RegisterPage } from "../features/landing/RegisterPage";
import { DashboardHome } from "../features/dashboard/DashboardHome";
import { UploadPage } from "../features/upload/UploadPage";
import { PlanPage } from "../features/dashboard/PlanPage";
import { ReviewQueuePage } from "../features/review/ReviewQueuePage";
import { ReviewDocumentPage } from "../features/review/ReviewDocumentPage";
import { HospitalConsole } from "../features/hospital/HospitalConsole";
import { AdminConsole } from "../features/admin/AdminConsole";
import { SettingsPage } from "../features/settings/SettingsPage";

function Shell({ children }: { children: React.ReactNode }) {
  return <AppShell>{children}</AppShell>;
}

export function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="/" element={<LandingPage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />

        <Route
          path="/app"
          element={
            <RequireAuth>
              <Shell>
                <DashboardHome />
              </Shell>
            </RequireAuth>
          }
        />
        <Route
          path="/app/upload"
          element={
            <RequireAuth>
              <Shell>
                <UploadPage />
              </Shell>
            </RequireAuth>
          }
        />
        <Route
          path="/app/documents/:documentId"
          element={
            <RequireAuth>
              <Shell>
                <PlanPage />
              </Shell>
            </RequireAuth>
          }
        />
        <Route
          path="/app/settings"
          element={
            <RequireAuth>
              <Shell>
                <SettingsPage />
              </Shell>
            </RequireAuth>
          }
        />
        <Route
          path="/review"
          element={
            <RequireAuth roles={["doctor"]}>
              <Shell>
                <ReviewQueuePage />
              </Shell>
            </RequireAuth>
          }
        />
        <Route
          path="/review/:documentId"
          element={
            <RequireAuth roles={["doctor"]}>
              <Shell>
                <ReviewDocumentPage />
              </Shell>
            </RequireAuth>
          }
        />
        <Route
          path="/hospital"
          element={
            <RequireAuth roles={["hospital_admin", "doctor"]}>
              <Shell>
                <HospitalConsole />
              </Shell>
            </RequireAuth>
          }
        />
        <Route
          path="/admin"
          element={
            <RequireAuth roles={["platform_admin"]}>
              <Shell>
                <AdminConsole />
              </Shell>
            </RequireAuth>
          }
        />
        <Route
          path="*"
          element={
            <div className="grid min-h-screen place-items-center bg-sand-50 px-4 text-center">
              <div>
                <p className="text-5xl">🧭</p>
                <h1 className="mt-3 text-2xl font-extrabold text-ink-900">Page not found</h1>
                <a href="/" className="btn-primary mt-4">
                  Go home
                </a>
              </div>
            </div>
          }
        />
      </Routes>
    </AuthProvider>
  );
}
