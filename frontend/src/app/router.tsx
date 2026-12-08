import { Routes, Route, Navigate, Outlet } from "react-router-dom";
import MainLayout from "./layouts/MainLayout";
import LoginPage from "../pages/LoginPage";
import RegisterPage from "../pages/RegisterPage";
import GatewayPage from "../pages/GatewayPage";
import WorkspacePage from "../pages/WorkspaceRoute";

function RequireSession() {
  return localStorage.getItem("access_token") ? <Outlet /> : <Navigate to="/login" replace />;
}

export function AppRouter() {
  return (
    <Routes>
      <Route element={<MainLayout />}>
        <Route path="/" element={<Navigate to="/login" replace />} />
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route element={<RequireSession />}>
          <Route path="/gateway" element={<GatewayPage />} />
          <Route path="/workspace/:section" element={<WorkspacePage />} />
          <Route path="/workspace" element={<Navigate to="/workspace/chatspace" replace />} />
        </Route>
        {/* Catch-all redirect to login */}
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Route>
    </Routes>
  );
}
