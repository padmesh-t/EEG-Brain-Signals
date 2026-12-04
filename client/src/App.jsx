import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import UserAuthPage from './pages/UserAuthPage';
import DashboardPage from './pages/DashboardPage';
import CalibratePage from './pages/CalibratePage';
import GuardianAuthPage from './pages/GuardianAuthPage';
import GuardianDashboardPage from './pages/GuardianDashboardPage';

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Navigate to="/login" replace />} />
        <Route path="/login" element={<UserAuthPage />} />
        <Route path="/dashboard" element={<DashboardPage />} />
        <Route path="/calibrate" element={<CalibratePage />} />
        <Route path="/guardian/login" element={<GuardianAuthPage />} />
        <Route path="/guardian/dashboard" element={<GuardianDashboardPage />} />
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
