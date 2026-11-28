import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import { Loading } from "./components/ui";
import { AuthProvider, FilterProvider, useAuth } from "./context";
import { LangProvider, t, useLang } from "./i18n";
import Admin from "./pages/Admin";
import Anomalies from "./pages/Anomalies";
import { IncidentDetail } from "./pages/Incidents";
import AnomalyDetail from "./pages/AnomalyDetail";
import LoadData from "./pages/LoadData";
import LookAhead from "./pages/LookAhead";
import Channels from "./pages/Channels";
import Login from "./pages/Login";
import MerchantDetail from "./pages/MerchantDetail";
import Merchants from "./pages/Merchants";
import Overview from "./pages/Overview";
import Rules from "./pages/Rules";
import Reports, { ReportView } from "./pages/Reports";
import Settings from "./pages/Settings";
import Transactions from "./pages/Transactions";

function Routed() {
  const { user, ready } = useAuth();
  if (!ready) return <Loading text={t("Starting…")} />;
  if (!user) return <Login />;
  return (
    <FilterProvider>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<Overview />} />
          <Route path="overview" element={<Navigate to="/" replace />} />
          <Route path="queue" element={<Navigate to="/anomalies" replace />} />
          <Route path="actions" element={<Navigate to="/anomalies" replace />} />
          <Route path="anomalies" element={<Anomalies />} />
          <Route path="forecast" element={<LookAhead />} />
          <Route path="channels" element={<Channels />} />
          <Route path="anomalies/:id" element={<AnomalyDetail />} />
          <Route path="incidents" element={<Navigate to="/reports" replace />} />
          <Route path="reports" element={<Reports />} />
          <Route path="reports/incidents/:id" element={<IncidentDetail />} />
          <Route path="reports/:id" element={<ReportView />} />
          <Route path="rules" element={<Rules />} />
          <Route path="merchants" element={<Merchants />} />
          <Route path="merchants/:id" element={<MerchantDetail />} />
          <Route path="transactions" element={<Transactions />} />
          <Route path="results" element={<Navigate to="/" replace />} />
          <Route path="admin" element={user.role === "admin" ? <Admin /> : <Navigate to="/" replace />} />
          <Route path="data" element={user.role === "admin" ? <LoadData /> : <Navigate to="/" replace />} />
          <Route path="settings" element={user.role === "admin" ? <Settings /> : <Navigate to="/" replace />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </FilterProvider>
  );
}

function LangRemount() {
  const { lang } = useLang();
  return <Routed key={lang} />;
}

export default function App() {
  return (
    <BrowserRouter>
      <LangProvider>
        <AuthProvider>
          <LangRemount />
        </AuthProvider>
      </LangProvider>
    </BrowserRouter>
  );
}
