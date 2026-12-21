import { Routes, Route, Navigate } from 'react-router-dom';
import Layout from './components/Layout';
import AuthGate from './components/AuthGate';
import Dashboard from './pages/Dashboard';
import Queries from './pages/Queries';
import Warehouses from './pages/Warehouses';
import Users from './pages/Users';
import Teams from './pages/Teams';
import Anomalies from './pages/Anomalies';
import Reports from './pages/Reports';
import Settings from './pages/Settings';
import Dbt from './pages/Dbt';
import Savings from './pages/Savings';
import Accounts from './pages/Accounts';

export default function App() {
  return (
    <AuthGate>
      <Layout>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/accounts" element={<Accounts />} />
          <Route path="/savings" element={<Savings />} />
          <Route path="/queries" element={<Queries />} />
          <Route path="/warehouses" element={<Warehouses />} />
          <Route path="/users" element={<Users />} />
          <Route path="/teams" element={<Teams />} />
          <Route path="/dbt" element={<Dbt />} />
          <Route path="/anomalies" element={<Anomalies />} />
          <Route path="/reports" element={<Reports />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Layout>
    </AuthGate>
  );
}
