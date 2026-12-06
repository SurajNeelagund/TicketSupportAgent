import React, { useEffect, useRef, useState } from "react";
import { CheckCircle2, Headphones, HeartPulse, Send, Ticket as TicketIcon, User, UserCheck } from "lucide-react";

const FILTERS = ["all", "open", "in_progress", "resolved"];

const QUICK_REPLIES = [
  {
    label: "Appointment Rescheduled",
    text: "Hi! I've updated your doctor appointment as requested. You will receive a confirmation message shortly. Is there anything else I can help with?",
  },
  {
    label: "Visit Your Hospital",
    text: "For an in-person check, please visit your assigned MedPulse hospital's outpatient desk where our medical team can assist you directly.",
  },
  {
    label: "Resent Video Link",
    text: "I have resent your telehealth video link to your email. Please open it in Chrome or Safari and tap 'Allow' for your camera and microphone.",
  },
  {
    label: "Lab / Rx Ready",
    text: "Your doctor has signed off on your report and prescription—you can view and download them now under 'Health Records' in your portal.",
  },
  {
    label: "Billing Adjusted",
    text: "I've reviewed your visit invoice and processed the adjustment. The updated amount will reflect within 3–5 business days.",
  },
];

const QUICK_RESOLVE_NOTES = [
  "Appointment rescheduled for patient",
  "Advised in-person hospital visit",
  "Telehealth link & audio issue fixed",
  "Billing / refund adjustment processed",
];

export default function AgentDashboard() {
  const [tickets, setTickets] = useState([]);
  const [filter, setFilter] = useState("all");
  const [selectedId, setSelectedId] = useState(null);
  const [activeConv, setActiveConv] = useState(null);
  const [agentName, setAgentName] = useState("Sarah (Care Coordinator)");
  const [replyText, setReplyText] = useState("");
  const [loading, setLoading] = useState(false);
  const messagesEndRef = useRef(null);

  const fetchTickets = async () => {
    try {
      const res = await fetch("/api/tickets");
      const data = await res.json();
      setTickets(data);
      if (!selectedId && data.length > 0) {
        setSelectedId(data[0].id);
      }
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    fetchTickets();
  }, []);

  useEffect(() => {
    const ticket = tickets.find((t) => t.id === selectedId);
    if (!ticket) {
      setActiveConv(null);
      return;
    }
    fetch(`/api/conversations/${ticket.conversation_id}`)
      .then((r) => r.json())
      .then((data) => setActiveConv(data))
      .catch(() => {});
  }, [selectedId, tickets.length]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [activeConv?.messages?.length]);

  useEffect(() => {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/agent`);

    ws.onmessage = (event) => {
      const data = JSON.parse(event.data);
      if (data.type === "new_ticket" || data.type === "ticket_updated") {
        fetchTickets();
      }
      if (data.message && data.conversation_id) {
        setActiveConv((prev) => {
          if (!prev || prev.id !== data.conversation_id) return prev;
          if (prev.messages.some((m) => m.id === data.message.id)) return prev;
          return { ...prev, messages: [...prev.messages, data.message] };
        });
      }
    };

    return () => ws.close();
  }, []);

  const filteredTickets = tickets.filter((t) => (filter === "all" ? true : t.status === filter));
  const selectedTicket = tickets.find((t) => t.id === selectedId);

  const claimTicket = async () => {
    if (!selectedTicket) return;
    setLoading(true);
    try {
      await fetch(`/api/tickets/${selectedTicket.id}/claim`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ agent_name: agentName }),
      });
      await fetchTickets();
      const convRes = await fetch(`/api/conversations/${selectedTicket.conversation_id}`);
      setActiveConv(await convRes.json());
    } finally {
      setLoading(false);
    }
  };

  const sendReplyContent = async (text) => {
    const content = text.trim();
    if (!selectedTicket || !content || loading) return;
    setReplyText("");
    setLoading(true);
    try {
      const res = await fetch(`/api/tickets/${selectedTicket.id}/reply`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ agent_name: agentName, content }),
      });
      const msg = await res.json();
      setActiveConv((prev) => {
        if (!prev) return prev;
        if (prev.messages.some((m) => m.id === msg.id)) return prev;
        return { ...prev, messages: [...prev.messages, msg] };
      });
      fetchTickets();
    } finally {
      setLoading(false);
    }
  };

  const sendReply = (e) => {
    e.preventDefault();
    sendReplyContent(replyText);
  };

  const resolveTicket = async (note = "Resolved by Care Coordinator.") => {
    if (!selectedTicket) return;
    setLoading(true);
    try {
      await fetch(`/api/tickets/${selectedTicket.id}/resolve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          agent_name: agentName,
          resolution_note: note,
        }),
      });
      await fetchTickets();
      const convRes = await fetch(`/api/conversations/${selectedTicket.conversation_id}`);
      setActiveConv(await convRes.json());
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="agent-grid">
      <div className="ticket-list-panel">
        <div className="panel-header">
          <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700 }}>
            <TicketIcon size={17} /> Patient Tickets ({tickets.length})
          </div>
          <button className="btn" onClick={fetchTickets} style={{ padding: "5px 10px", fontSize: "0.78rem" }}>
            Refresh
          </button>
        </div>

        <div className="filter-tabs">
          {FILTERS.map((f) => (
            <button
              key={f}
              type="button"
              className={`filter-tab ${filter === f ? "active" : ""}`}
              onClick={() => setFilter(f)}
            >
              {f === "all" ? "All" : f === "in_progress" ? "Active" : f.charAt(0).toUpperCase() + f.slice(1)}
            </button>
          ))}
        </div>

        <div style={{ padding: "10px 12px", borderBottom: "1px solid var(--border)" }}>
          <label style={{ fontSize: "0.74rem", color: "var(--muted)", display: "block", marginBottom: 4 }}>
            Care Coordinator Name
          </label>
          <input
            className="input"
            style={{ width: "100%", padding: "8px 10px", fontSize: "0.86rem" }}
            value={agentName}
            onChange={(e) => setAgentName(e.target.value)}
          />
        </div>

        <div className="ticket-list">
          {filteredTickets.length === 0 ? (
            <div style={{ padding: 20, textAlign: "center", color: "var(--muted)", fontSize: "0.86rem" }}>
              No escalated patient tickets in this view.
            </div>
          ) : (
            filteredTickets.map((t) => (
              <button
                key={t.id}
                type="button"
                className={`ticket-card ${t.id === selectedId ? "selected" : ""}`}
                onClick={() => setSelectedId(t.id)}
              >
                <div className="ticket-card-top">
                  <strong>{t.ticket_number}</strong>
                  <div style={{ display: "flex", gap: 6 }}>
                    <span
                      className={`pill ${
                        t.priority === "urgent" || t.priority === "high" ? "rose" : "amber"
                      }`}
                      style={{ padding: "2px 7px", fontSize: "0.68rem" }}
                    >
                      {t.priority.toUpperCase()}
                    </span>
                    <span
                      className={`pill ${
                        t.status === "resolved" ? "green" : t.status === "in_progress" ? "sky" : "rose"
                      }`}
                      style={{ padding: "2px 7px", fontSize: "0.68rem" }}
                    >
                      {t.status}
                    </span>
                  </div>
                </div>
                <div className="ticket-subject">{t.subject}</div>
                <div className="ticket-meta">
                  {t.customer_name} • {t.category}
                </div>
              </button>
            ))
          )}
        </div>
      </div>

      <div className="ticket-detail-panel">
        {!selectedTicket ? (
          <div style={{ margin: "auto", color: "var(--muted)", textAlign: "center", padding: 24 }}>
            Select a patient ticket from the queue to view the conversation history and respond live.
          </div>
        ) : (
          <>
            <div className="panel-header" style={{ flexWrap: "wrap" }}>
              <div>
                <div style={{ fontWeight: 700, fontSize: "1rem" }}>
                  {selectedTicket.ticket_number}: {selectedTicket.subject}
                </div>
                <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginTop: 2 }}>
                  Patient: {selectedTicket.customer_name}
                  {selectedTicket.customer_email ? ` (${selectedTicket.customer_email})` : ""} •{" "}
                  {selectedTicket.summary}
                </div>
              </div>
              <div style={{ display: "flex", gap: 8 }}>
                {selectedTicket.status !== "resolved" && (
                  <>
                    <button className="btn btn-primary" onClick={claimTicket} disabled={loading}>
                      <UserCheck size={15} /> {selectedTicket.assigned_agent ? "Re-Claim" : "Claim & Join"}
                    </button>
                    <button
                      className="btn btn-success"
                      onClick={() => resolveTicket("Resolved by Care Coordinator.")}
                      disabled={loading}
                    >
                      <CheckCircle2 size={15} /> Resolve Ticket
                    </button>
                  </>
                )}
              </div>
            </div>

            <div className="messages-area">
              {(activeConv?.messages || []).map((msg) => (
                <div key={msg.id} className={`msg-row ${msg.sender_type}`}>
                  {msg.sender_type !== "system" && (
                    <div className="msg-meta">
                      {msg.sender_type === "customer" ? (
                        <User size={12} />
                      ) : msg.sender_type === "ai" ? (
                        <HeartPulse size={12} />
                      ) : (
                        <Headphones size={12} />
                      )}
                      <span>{msg.sender_name}</span>
                    </div>
                  )}
                  <div className="msg-bubble">{msg.content}</div>
                </div>
              ))}
              <div ref={messagesEndRef} />
            </div>

            <div className="composer-area">
              {selectedTicket.status !== "resolved" && (
                <div className="preset-strip">
                  <div className="preset-row">
                    <span className="preset-label">Quick Replies:</span>
                    {QUICK_REPLIES.map((qr) => (
                      <button
                        key={qr.label}
                        type="button"
                        className="preset-btn"
                        onClick={() => setReplyText(qr.text)}
                        disabled={loading}
                        title="Fill message box with preset reply"
                      >
                        {qr.label}
                      </button>
                    ))}
                  </div>
                  <div className="preset-row">
                    <span className="preset-label">Quick Resolve:</span>
                    {QUICK_RESOLVE_NOTES.map((note) => (
                      <button
                        key={note}
                        type="button"
                        className="preset-btn resolve"
                        onClick={() => resolveTicket(note)}
                        disabled={loading}
                        title="Resolve ticket immediately with this note"
                      >
                        ✓ {note}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              <form className="composer-row" onSubmit={sendReply}>
                <input
                  className="input"
                  placeholder={
                    selectedTicket.status === "resolved"
                      ? "Ticket is resolved."
                      : "Reply directly to the patient (or pick a Quick Reply above)..."
                  }
                  value={replyText}
                  onChange={(e) => setReplyText(e.target.value)}
                  disabled={loading || selectedTicket.status === "resolved"}
                />
                <button
                  className="btn btn-primary"
                  type="submit"
                  disabled={loading || selectedTicket.status === "resolved" || !replyText.trim()}
                >
                  <Send size={15} /> Send Reply
                </button>
              </form>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
