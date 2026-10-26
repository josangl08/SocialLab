import React from 'react';
import { BrowserRouter as Router, Routes, Route, Navigate, useLocation, useSearchParams } from 'react-router-dom';
import Login from './components/auth/Login';
import Register from './components/auth/Register';
import Dashboard from './components/dashboard/Dashboard';
import PlannerPage from './components/planner/PlannerPage';
import Analytics from './components/analytics/Analytics';
import SettingsPage from './components/settings/SettingsPage';
import HermesMind from './components/hermes-mind/HermesMind';
import StrategyPage from './components/strategy/StrategyPage';
import MainLayout from './components/layout/MainLayout';
import HermesStudioPage from './components/studio/HermesStudioPage';
import type { WorkshopType } from './types';
import { AuthProvider, useAuth } from './context/AuthContext';
import './App.css';
import 'bootstrap/dist/css/bootstrap.min.css';

interface ProtectedRouteProps {
  children: React.ReactNode;
}

const ProtectedRoute: React.FC<ProtectedRouteProps> = ({ children }) => {
  const { isAuthenticated } = useAuth();
  return isAuthenticated ? <MainLayout>{children}</MainLayout> : <Navigate to="/login" replace />;
};

export const RedirectWithQuery: React.FC<{ to: string }> = ({ to }) => {
  const location = useLocation();
  return <Navigate to={`${to}${location.search}`} replace />;
};

const PieceStudioRedirect: React.FC = () => {
  const location = useLocation();
  const query = location.search.replace(/^\?/, '');
  return <Navigate to={`/studio?mode=piece${query ? `&${query}` : ''}`} replace />;
};

const StudioRoute: React.FC = () => {
  const [searchParams] = useSearchParams();
  const modeParam = searchParams.get('mode');
  const initialMode = modeParam === 'piece' ? 'piece' : searchParams.get('session') ? 'line' : 'hub';
  return (
    <HermesStudioPage
      initialMode={initialMode}
      initialWorkshop={(searchParams.get('workshop') as WorkshopType | null) ?? null}
      initialSessionId={searchParams.get('session')}
    />
  );
};

function App() {
  return (
    <Router>
      <AuthProvider>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          
          {/* Rutas protegidas dentro del MainLayout */}
          <Route
            path="/dashboard"
            element={
              <ProtectedRoute>
                <Dashboard />
              </ProtectedRoute>
            }
          />
          <Route
            path="/create-post"
            element={<RedirectWithQuery to="/generate" />}
          />
          <Route
            path="/planner"
            element={
              <ProtectedRoute>
                <PlannerPage />
              </ProtectedRoute>
            }
          />
          <Route path="/generate" element={<ProtectedRoute><PieceStudioRedirect /></ProtectedRoute>} />
          <Route
            path="/studio"
            element={
              <ProtectedRoute>
                <StudioRoute />
              </ProtectedRoute>
            }
          />
          <Route
            path="/analytics"
            element={
              <ProtectedRoute>
                <Analytics />
              </ProtectedRoute>
            }
          />
          <Route
            path="/settings"
            element={
              <ProtectedRoute>
                <SettingsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/hermes-mind"
            element={
              <ProtectedRoute>
                <HermesMind />
              </ProtectedRoute>
            }
          />
          <Route
            path="/strategy"
            element={
              <ProtectedRoute>
                <StrategyPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/profile"
            element={<Navigate to="/settings" replace />}
          />
          <Route
            path="/accounts"
            element={<Navigate to="/settings" replace />}
          />

          {/* Redirigir a /dashboard si está autenticado, de lo contrario a /login */}
          <Route
            path="*"
            element={
              <AuthRedirect />
            }
          />
        </Routes>
      </AuthProvider>
    </Router>
  );
}

const AuthRedirect: React.FC = () => {
  const { isAuthenticated } = useAuth();
  return isAuthenticated ? <Navigate to="/dashboard" replace /> : <Navigate to="/login" replace />;
};

export default App;
