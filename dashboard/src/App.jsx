import { useEffect } from "react";
import { Link, NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { api } from "./api.js";
import { useApp, useLoad } from "./components/ui.jsx";
import Overview from "./pages/Overview.jsx";
import Resources from "./pages/Resources.jsx";
import Recommendations from "./pages/Recommendations.jsx";
import History from "./pages/History.jsx";
import Model from "./pages/Model.jsx";
import { Privacy, Terms } from "./pages/Legal.jsx";
import { longDate } from "./theme.js";

const NAV = [
  { to: "/", label: "Overview", end: true },
  { to: "/resources", label: "Resources" },
  { to: "/recommendations", label: "Recommendations" },
  { to: "/history", label: "History" },
  { to: "/model", label: "Model" },
];

const TITLES = { "/": "Overview", "/resources": "Resources", "/recommendations": "Recommendations", "/history": "History", "/model": "Model", "/terms": "Terms of use", "/privacy": "Privacy" };

export default function App() {
  const { rawOperator, setOperator } = useApp();
  const health = useLoad(() => api.health());
  const h = health.data;
  const loc = useLocation();
  useEffect(() => {
    document.title = `${TITLES[loc.pathname] || "CloudOpt"}, CloudOpt`;
    window.scrollTo(0, 0);
  }, [loc.pathname]);
  return (
    <div className="shell">
      <header className="topbar">
        <div className="topbar-inner">
          <Link to="/" className="wordmark" aria-label="CloudOpt, go to Overview">
            <span className="wordmark-name">CloudOpt</span>
            <span className="wordmark-sub">Cloud cost console</span>
          </Link>
          <nav className="nav" aria-label="Pages">
            {NAV.map((n) => (
              <NavLink key={n.to} to={n.to} end={n.end} data-testid={`nav-${n.label.toLowerCase()}`}>
                {n.label}
              </NavLink>
            ))}
          </nav>
          <div className="topbar-side">
            <div className="topbar-status">
              {h ? (
                <>
                  <div>
                    <strong>{h.adapter === "simulated" ? "Simulated AWS account" : `${h.adapter} adapter`}</strong>, {h.db_backend} database
                  </div>
                  <div>
                    Platform clock <span className="tnum" data-testid="sidebar-clock">{longDate(h.clock)}</span>
                  </div>
                </>
              ) : health.error ? (
                <span className="offline">API offline</span>
              ) : (
                <span>Connecting to the API</span>
              )}
            </div>
            <div className="operator">
              <label htmlFor="operator" title="Recorded as approver and executor on every action">
                Operator
              </label>
              <input
                id="operator"
                className="input"
                value={rawOperator}
                onChange={(e) => setOperator(e.target.value)}
                placeholder="your name"
                aria-describedby="operator-help"
                data-testid="operator"
              />
              <span id="operator-help" className="sr-only">
                Recorded as approver and executor on every action.
              </span>
            </div>
          </div>
        </div>
      </header>
      <main className="main">
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/resources" element={<Resources />} />
          <Route path="/recommendations" element={<Recommendations />} />
          <Route path="/history" element={<History />} />
          <Route path="/model" element={<Model />} />
          <Route path="/terms" element={<Terms />} />
          <Route path="/privacy" element={<Privacy />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
      <footer className="footer">
        <div className="footer-inner">
          <span>CloudOpt, capstone project of Batch A7-16, Mohan Babu University, 2026-27. Academic demo, not a commercial service.</span>
          <nav aria-label="Footer">
            <Link to="/terms" data-testid="link-terms">Terms of use</Link>
            <Link to="/privacy" data-testid="link-privacy">Privacy</Link>
            <a href="/docs">API reference</a>
          </nav>
        </div>
      </footer>
    </div>
  );
}
