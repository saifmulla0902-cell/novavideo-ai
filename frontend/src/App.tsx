import { BrowserRouter, Navigate, Route, Routes } from "react-router";
import { AdminRoute, ProtectedRoute } from "./components/ProtectedRoute";
import { AuthProvider } from "./context/AuthContext";
import { AppLayout } from "./layouts/AppLayout";
import { AdminPanelPage } from "./pages/AdminPanelPage";
import { AuthCallbackPage } from "./pages/AuthCallbackPage";
import { CreditsPage } from "./pages/CreditsPage";
import { DashboardPage } from "./pages/DashboardPage";
import { GenerationHistoryPage } from "./pages/GenerationHistoryPage";
import { HelpCenterPage } from "./pages/HelpCenterPage";
import { ImageStudioPage } from "./pages/ImageStudioPage";
import { LandingPage } from "./pages/LandingPage";
import { LoginPage } from "./pages/LoginPage";
import { MyCreationsPage } from "./pages/MyCreationsPage";
import { MyProjectsPage } from "./pages/MyProjectsPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { ProfilePage } from "./pages/ProfilePage";
import { SettingsPage } from "./pages/SettingsPage";
import { VideoStudioPage } from "./pages/VideoStudioPage";

export function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<LandingPage />} />
          <Route path="/login" element={<LoginPage />} />
          <Route path="/auth/callback" element={<AuthCallbackPage />} />

          <Route path="/app" element={<AppLayout />}>
            <Route index element={<Navigate to="/app/dashboard" replace />} />

            {/* Protected Workspace Routes */}
            <Route element={<ProtectedRoute />}>
              <Route path="dashboard" element={<DashboardPage />} />
              <Route path="video-studio" element={<VideoStudioPage />} />
              <Route path="image-studio" element={<ImageStudioPage />} />
              <Route path="creations" element={<MyCreationsPage />} />
              <Route path="projects" element={<MyProjectsPage />} />
              <Route path="history" element={<GenerationHistoryPage />} />
              <Route path="credits" element={<CreditsPage />} />
              <Route path="profile" element={<ProfilePage />} />
              <Route element={<AdminRoute />}>
                <Route path="admin" element={<AdminPanelPage />} />
              </Route>
            </Route>

            {/* Public Workspace Info & Diagnostics */}
            <Route path="settings" element={<SettingsPage />} />
            <Route path="help" element={<HelpCenterPage />} />
          </Route>

          {/* Convenience redirects */}
          <Route path="/dashboard" element={<Navigate to="/app/dashboard" replace />} />
          <Route path="/video-studio" element={<Navigate to="/app/video-studio" replace />} />
          <Route path="/image-studio" element={<Navigate to="/app/image-studio" replace />} />
          <Route path="/settings" element={<Navigate to="/app/settings" replace />} />

          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
}

export default App;
