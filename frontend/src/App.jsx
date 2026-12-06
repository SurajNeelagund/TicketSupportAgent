import React, { useEffect, useState } from "react";
import {
  ArrowLeftRight,
  Check,
  ClipboardList,
  Headphones,
  HeartPulse,
  Share2,
  Stethoscope,
} from "lucide-react";
import mockData from "./data/mockData.json";
import CustomerPortal from "./components/CustomerPortal.jsx";
import DoctorWorkspace from "./components/DoctorWorkspace.jsx";
import AgentDashboard from "./components/AgentDashboard.jsx";

const ROLE_KEY = "medpulse_role";
const DOCTOR_KEY = "medpulse_doctor_id";

export default function App() {
  const path = window.location.pathname;
  const initialRole = path.startsWith("/agent")
    ? "agent"
    : localStorage.getItem(ROLE_KEY) || "";
  const initialDoctorTab = path.startsWith("/workspace") ? "workspace" : "assistant";

  const [role, setRole] = useState(initialRole);
  const [doctorTab, setDoctorTab] = useState(initialDoctorTab);
  const [selectedDoctorId, setSelectedDoctorId] = useState(
    localStorage.getItem(DOCTOR_KEY) || mockData.doctors[0].id
  );
  const [health, setHealth] = useState(null);
  const [copied, setCopied] = useState(false);

  const activeDoctor =
    mockData.doctors.find((d) => d.id === selectedDoctorId) || mockData.doctors[0];

  useEffect(() => {
    fetch("/api/health")
      .then((r) => r.json())
      .then(setHealth)
      .catch(() => {});

    // Seed dummy patient records into backend once if empty so AI chatbot can read them
    fetch("/api/doctor/records")
      .then((r) => (r.ok ? r.json() : []))
      .then(async (existing) => {
        if (Array.isArray(existing) && existing.length === 0) {
          for (const pat of mockData.patients) {
            await fetch("/api/doctor/records", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify(pat),
            });
          }
        }
      })
      .catch(() => {});
  }, []);

  const chooseRole = (nextRole, docId = selectedDoctorId) => {
    setRole(nextRole);
    localStorage.setItem(ROLE_KEY, nextRole);
    if (nextRole === "doctor") {
      setSelectedDoctorId(docId);
      localStorage.setItem(DOCTOR_KEY, docId);
      setDoctorTab("assistant");
      window.history.replaceState({}, "", "/");
    } else {
      window.history.replaceState({}, "", "/agent");
    }
  };

  const switchRole = () => {
    setRole("");
    localStorage.removeItem(ROLE_KEY);
    window.history.replaceState({}, "", "/");
  };

  const switchDoctorTab = (next) => {
    setDoctorTab(next);
    window.history.replaceState({}, "", next === "workspace" ? "/workspace" : "/");
  };

  const copyShareLink = async () => {
    const suffix =
      role === "agent" ? "/agent" : doctorTab === "workspace" ? "/workspace" : "/";
    const url = window.location.origin + suffix;
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // ignore
    }
  };

  // Role Selection Welcome Screen
  if (!role) {
    return (
      <div className="app-shell">
        <header className="topbar">
          <div className="brand">
            <div className="brand-icon">
              <HeartPulse size={20} />
            </div>
            <div>
              <div style={{ lineHeight: 1.1 }}>MedPulse MD</div>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", fontWeight: 500 }}>
                Physician Support & Clinical Workspace
              </div>
            </div>
          </div>
          <span className="pill green">
            <span className="status-dot" /> Online
          </span>
        </header>

        <main className="main-content" style={{ alignItems: "center", justifyContent: "center" }}>
          <div className="role-gate">
            <div style={{ textAlign: "center", marginBottom: 8 }}>
              <h1 style={{ fontSize: "1.65rem", fontWeight: 700, marginBottom: 8 }}>
                Welcome to MedPulse MD
              </h1>
              <p style={{ color: "var(--muted)", fontSize: "0.96rem", maxWidth: 520, margin: "0 auto" }}>
                Choose your workspace to continue. Doctors and Support Agents each have a dedicated, distraction-free experience.
              </p>
            </div>

            <div className="role-cards">
              <div className="role-card">
                <div className="role-icon doctor">
                  <Stethoscope size={24} />
                </div>
                <h2>I am a Doctor</h2>
                <p>
                  Chat or speak with your Assistant, raise tickets to reach On-Call Specialists, and manage patient symptoms & prescriptions via Voice, Image OCR, or Text.
                </p>

                <div style={{ width: "100%", textAlign: "left" }}>
                  <label style={{ fontSize: "0.76rem", fontWeight: 600, color: "var(--muted)", display: "block", marginBottom: 5 }}>
                    Select Your Profile
                  </label>
                  <select
                    className="input"
                    style={{ width: "100%", padding: "10px 12px" }}
                    value={selectedDoctorId}
                    onChange={(e) => setSelectedDoctorId(e.target.value)}
                  >
                    {mockData.doctors.map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.name} — {d.specialty}
                      </option>
                    ))}
                  </select>
                </div>

                <button
                  type="button"
                  className="btn btn-primary"
                  style={{ width: "100%", padding: "12px 16px" }}
                  onClick={() => chooseRole("doctor", selectedDoctorId)}
                >
                  Enter Doctor Portal
                </button>
              </div>

              <div className="role-card">
                <div className="role-icon agent">
                  <Headphones size={24} />
                </div>
                <h2>I am a Support / On-Call Agent</h2>
                <p>
                  Access the dedicated Support & On-Call Desk to view escalated doctor tickets, reply live via WebSockets, and resolve requests with one-click presets.
                </p>
                <div style={{ flex: 1 }} />
                <button
                  type="button"
                  className="btn btn-primary"
                  style={{ width: "100%", padding: "12px 16px" }}
                  onClick={() => chooseRole("agent")}
                >
                  Open Agent Desk
                </button>
              </div>
            </div>
          </div>
        </main>
      </div>
    );
  }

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
              {role === "doctor"
                ? `${activeDoctor.name} • ${activeDoctor.specialty}`
                : "On-Call & Support Agent Desk"}
            </div>
          </div>
        </div>

        {/* Separated Navigation: Doctor only sees Assistant + Workspace; Agent only sees Support Desk */}
        {role === "doctor" ? (
          <div className="nav-tabs">
            <button
              type="button"
              className={`nav-tab ${doctorTab === "assistant" ? "active" : ""}`}
              onClick={() => switchDoctorTab("assistant")}
            >
              <Stethoscope size={15} /> Doctor Assistant
            </button>
            <button
              type="button"
              className={`nav-tab ${doctorTab === "workspace" ? "active" : ""}`}
              onClick={() => switchDoctorTab("workspace")}
            >
              <ClipboardList size={15} /> Patient Records & OCR
            </button>
          </div>
        ) : (
          <div className="nav-tabs">
            <button type="button" className="nav-tab active">
              <Headphones size={15} /> Escalated Doctor Tickets
            </button>
          </div>
        )}

        <div className="topbar-right">
          <button type="button" className="btn" onClick={copyShareLink}>
            {copied ? <Check size={15} /> : <Share2 size={15} />}
            {copied ? "Copied" : "Share"}
          </button>
          <button type="button" className="btn" onClick={switchRole} title="Switch between Doctor and Agent roles">
            <ArrowLeftRight size={15} /> Switch Role
          </button>
        </div>
      </header>

      <main className="main-content">
        {role === "agent" ? (
          <AgentDashboard />
        ) : doctorTab === "workspace" ? (
          <DoctorWorkspace activeDoctor={activeDoctor} doctors={mockData.doctors} />
        ) : (
          <CustomerPortal health={health} activeDoctor={activeDoctor} />
        )}
      </main>
    </div>
  );
}
