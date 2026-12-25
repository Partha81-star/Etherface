import { useCallback, useState } from "react";
import {
  ADMIN_TOKEN_KEY,
  MEMBER_TOKEN_KEY,
  logoutSession,
  type AdminSession,
  type FaceAuthentication,
} from "./api/client";
import { ServerBanner } from "./components/ServerBanner";
import { ServerProvider } from "./context/ServerContext";
import { ToastProvider } from "./context/ToastContext";
import { useRoute } from "./hooks/useRoute";
import { AdminDashboardPage } from "./pages/AdminDashboardPage";
import { AdminLoginPage } from "./pages/AdminLoginPage";
import { DemoPage } from "./pages/DemoPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { PortalHome } from "./pages/PortalHome";
import { UserAccountPage } from "./pages/UserAccountPage";
import { UserLoginPage } from "./pages/UserLoginPage";
import { clearAuthResult, storeAuthResult } from "./utils/session";

function Routes() {
  const { path, navigate } = useRoute();
  const [adminToken, setAdminToken] = useState<string | null>(() => sessionStorage.getItem(ADMIN_TOKEN_KEY));
  const [memberToken, setMemberToken] = useState<string | null>(() => sessionStorage.getItem(MEMBER_TOKEN_KEY));

  const adminAuthenticated = useCallback((session: AdminSession) => {
    sessionStorage.setItem(ADMIN_TOKEN_KEY, session.access_token);
    setAdminToken(session.access_token);
    navigate("/admin/dashboard");
  }, [navigate]);

  const memberAuthenticated = useCallback((session: FaceAuthentication) => {
    sessionStorage.setItem(MEMBER_TOKEN_KEY, session.access_token);
    storeAuthResult(session);
    setMemberToken(session.access_token);
    navigate("/account");
  }, [navigate]);

  const logoutAdmin = useCallback(() => {
    const token = sessionStorage.getItem(ADMIN_TOKEN_KEY);
    sessionStorage.removeItem(ADMIN_TOKEN_KEY);
    setAdminToken(null);
    navigate("/admin", true);
    if (token) void logoutSession(token).catch(() => undefined);
  }, [navigate]);

  const logoutMember = useCallback(() => {
    const token = sessionStorage.getItem(MEMBER_TOKEN_KEY);
    sessionStorage.removeItem(MEMBER_TOKEN_KEY);
    clearAuthResult();
    setMemberToken(null);
    navigate("/login", true);
    if (token) void logoutSession(token).catch(() => undefined);
  }, [navigate]);

  const route = path.replace(/\/+$/, "") || "/";
  switch (route) {
    case "/":
      return <PortalHome navigate={navigate} />;
    case "/demo":
      return <DemoPage navigate={navigate} />;
    case "/login":
      return <UserLoginPage navigate={navigate} onAuthenticated={memberAuthenticated} />;
    case "/account":
      return memberToken
        ? <UserAccountPage token={memberToken} navigate={navigate} onLogout={logoutMember} />
        : <UserLoginPage navigate={navigate} onAuthenticated={memberAuthenticated} />;
    case "/admin":
    case "/admin/dashboard":
      return adminToken
        ? <AdminDashboardPage token={adminToken} navigate={navigate} onLogout={logoutAdmin} />
        : <AdminLoginPage navigate={navigate} onAuthenticated={adminAuthenticated} />;
    default:
      return <NotFoundPage navigate={navigate} />;
  }
}

export default function App() {
  return (
    <ServerProvider>
      <ToastProvider>
        <ServerBanner />
        <Routes />
      </ToastProvider>
    </ServerProvider>
  );
}
