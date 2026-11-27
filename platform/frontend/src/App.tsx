import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import { Loading } from "./components/ui";
import { AuthProvider, FilterProvider, useAuth } from "./context";
import Admin from "./pages/Admin";
import Anomalies from "./pages/Anomalies";
import AnomalyDetail from "./pages/AnomalyDetail";
import Incidents from "./pages/Incidents";
import Rules from "./pages/Rules";
import LoadData from "./pages/LoadData";
import Login from "./pages/Login";
import MerchantDetail from "./pages/MerchantDetail";
import Merchants from "./pages/Merchants";
import Overview from "./pages/Overview";
import ResultsPage from "./pages/Results";
import Transactions from "./pages/Transactions";

function Routed() {
  const { user, ready } = useAuth();
  if (!ready) return <Loading text="Starting…" />;
  if (!user) return <Login />;
  return (
    <FilterProvider>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<ResultsPage />} />
          <Route path="overview" element={<Overview />} />
          <Route path="anomalies" element={<Anomalies />} />
          <Route path="anomalies/:id" element={<AnomalyDetail />} />
          <Route path="incidents" element={<Incidents />} />
          <Route path="rules" element={<Rules />} />
          <Route path="merchants" element={<Merchants />} />
          <Route path="merchants/:id" element={<MerchantDetail />} />
          <Route path="transactions" element={<Transactions />} />
          <Route path="results" element={<Navigate to="/" replace />} />
          <Route path="admin" element={user.role === "admin" ? <Admin /> : <Navigate to="/" replace />} />
          <Route path="data" element={user.role === "admin" ? <LoadData /> : <Navigate to="/" replace />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </FilterProvider>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Routed />
      </AuthProvider>
    </BrowserRouter>
  );
}
