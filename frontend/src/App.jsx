import React, { useEffect, useState } from "react";
import { Check, Headphones, HeartPulse, MessageSquareHeart, Share2 } from "lucide-react";
import CustomerPortal from "./components/CustomerPortal.jsx";
import AgentDashboard from "./components/AgentDashboard.jsx";

export default function App() {
  const initialTab = window.location.pathname.startsWith("/agent") ? "agent" : "customer";
  const [tab, setTab] = useState(initialTab);
  const [health, setHealth] = useState(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    fetch("/api/health")
      .then((r) => r.json())
      .then(setHealth)
      .catch(() => {});
  }, []);

  const switchTab = (next) => {
    setTab(next);
    window.history.replaceState({}, "", next === "agent" ? "/agent" : "/");
  };

  const copyShareLink = async () => {
    const url = window.location.origin + (tab === "agent" ? "/agent" : "/");
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // ignore
    }
  };

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-icon">
            <HeartPulse size={19} />
          </div>
          <div>
            <div style={{ lineHeight: 1.1 }}>MedPulse MD</div>
            <div style={{ fontSize: "0.7rem", color: "var(--muted)", fontWeight: 500 }}>
              Patient Care & Coordination
            </div>
          </div>
        </div>

        <div className="nav-tabs">
          <button
            type="button"
            className={`nav-tab ${tab === "customer" ? "active" : ""}`}
            onClick={() => switchTab("customer")}
          >
            <MessageSquareHeart size={15} /> Patient Support
          </button>
          <button
            type="button"
            className={`nav-tab ${tab === "agent" ? "active" : ""}`}
            onClick={() => switchTab("agent")}
          >
            <Headphones size={15} /> Care Coordinator Desk
          </button>
        </div>

        <div className="topbar-right">
          <span className="pill green">
            <span className="status-dot" /> 24/7 Support Online
          </span>
          <button type="button" className="btn" onClick={copyShareLink}>
            {copied ? <Check size={15} /> : <Share2 size={15} />}
            {copied ? "Link Copied" : "Share Link"}
          </button>
        </div>
      </header>

      <main className="main-content">
        {tab === "customer" ? <CustomerPortal health={health} /> : <AgentDashboard />}
      </main>
    </div>
  );
}
