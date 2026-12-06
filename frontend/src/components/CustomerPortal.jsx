import React, { useEffect, useRef, useState } from "react";
import {
  CheckCircle2,
  Headphones,
  HeartPulse,
  Mic,
  PhoneCall,
  RefreshCw,
  Send,
  Square,
  Ticket as TicketIcon,
  User,
  Volume2,
  VolumeX,
} from "lucide-react";

const STORAGE_KEY = "medpulse_conv_id";

const QUICK_PROMPTS = [
  "Change or book my doctor visit",
  "Trouble joining my video call",
  "Find my lab report or prescription",
  "Question about my hospital bill",
];

export default function CustomerPortal({ health }) {
  const [conversation, setConversation] = useState(null);
  const [customerName, setCustomerName] = useState("");
  const [customerEmail, setCustomerEmail] = useState("");
  const [inputText, setInputText] = useState("");
  const [loading, setLoading] = useState(false);
  const [voiceMode, setVoiceMode] = useState(false);
  const [autoSpeak, setAutoSpeak] = useState(true);
  const [recording, setRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [voiceStatus, setVoiceStatus] = useState("Tap the microphone to speak");
  const [error, setError] = useState("");

  const messagesEndRef = useRef(null);
  const mediaRecorderRef = useRef(null);
  const streamRef = useRef(null);
  const chunksRef = useRef([]);
  const timerRef = useRef(null);
  const audioRef = useRef(null);
  const voiceModeRef = useRef(voiceMode);
  const autoSpeakRef = useRef(autoSpeak);

  useEffect(() => {
    voiceModeRef.current = voiceMode;
  }, [voiceMode]);

  useEffect(() => {
    autoSpeakRef.current = autoSpeak;
  }, [autoSpeak]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [conversation?.messages?.length, loading]);

  useEffect(() => {
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
      if (streamRef.current) streamRef.current.getTracks().forEach((t) => t.stop());
    };
  }, []);

  const playBase64Audio = (b64) => {
    if (!b64) return;
    try {
      if (audioRef.current) audioRef.current.pause();
      const audio = new Audio(`data:audio/mp3;base64,${b64}`);
      audioRef.current = audio;
      setVoiceStatus("Speaking response...");
      audio.onended = () => setVoiceStatus("Tap the microphone to speak");
      audio.play().catch(() => setVoiceStatus("Tap the microphone to speak"));
    } catch {
      setVoiceStatus("Tap the microphone to speak");
    }
  };

  useEffect(() => {
    const savedId = localStorage.getItem(STORAGE_KEY);
    if (!savedId) return;
    fetch(`/api/conversations/${savedId}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (data) setConversation(data);
        else localStorage.removeItem(STORAGE_KEY);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!conversation?.id) return;
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/chat/${conversation.id}`);

    ws.onmessage = async (event) => {
      const data = JSON.parse(event.data);
      setConversation((prev) => {
        if (!prev) return prev;
        let nextMessages = prev.messages || [];
        if (data.message && !nextMessages.some((m) => m.id === data.message.id)) {
          nextMessages = [...nextMessages, data.message];
        }
        return {
          ...prev,
          mode: data.mode || prev.mode,
          ticket: data.ticket !== undefined ? data.ticket : prev.ticket,
          messages: nextMessages,
        };
      });

      if (
        data.type === "new_message" &&
        data.message?.sender_type === "human_agent" &&
        (voiceModeRef.current || autoSpeakRef.current)
      ) {
        try {
          const res = await fetch("/api/tts", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text: data.message.content }),
          });
          const ttsData = await res.json();
          if (ttsData.audio_b64) playBase64Audio(ttsData.audio_b64);
        } catch {
          // ignore
        }
      }
    };

    return () => ws.close();
  }, [conversation?.id]);

  const startConversation = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      const res = await fetch("/api/conversations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          customer_name: customerName || "Patient",
          customer_email: customerEmail || "",
        }),
      });
      const data = await res.json();
      localStorage.setItem(STORAGE_KEY, data.id);
      setConversation(data);
    } catch {
      setError("Could not connect to support server.");
    } finally {
      setLoading(false);
    }
  };

  const resetConversation = () => {
    localStorage.removeItem(STORAGE_KEY);
    setConversation(null);
    setVoiceMode(false);
    setRecording(false);
    setError("");
  };

  const submitMessageText = async (text) => {
    const clean = text.trim();
    if (!clean || !conversation || loading) return;
    setInputText("");
    setLoading(true);
    setError("");

    try {
      const res = await fetch(`/api/conversations/${conversation.id}/messages`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content: clean, channel: "text" }),
      });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || "Failed to send message");
      }
      const data = await res.json();
      setConversation((prev) => {
        if (!prev) return prev;
        const msgs = [...prev.messages];
        for (const m of [data.customer_message, data.ai_message]) {
          if (m && !msgs.some((x) => x.id === m.id)) msgs.push(m);
        }
        return {
          ...prev,
          mode: data.mode || prev.mode,
          ai_turns: data.ai_turns ?? prev.ai_turns,
          ticket: data.ticket || prev.ticket,
          messages: msgs,
        };
      });
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const sendTextMessage = (e) => {
    e.preventDefault();
    submitMessageText(inputText);
  };

  const uploadRecordedAudio = async (blob, mimeType) => {
    if (!conversation || blob.size < 500) {
      setVoiceStatus("Recording too short — tap mic and speak clearly");
      return;
    }
    setLoading(true);
    setVoiceStatus("Processing voice message...");
    setError("");

    try {
      const formData = new FormData();
      const ext = mimeType.includes("mp4") ? "mp4" : "webm";
      formData.append("audio", blob, `voice.${ext}`);

      const res = await fetch(`/api/conversations/${conversation.id}/voice-audio`, {
        method: "POST",
        body: formData,
      });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || "Voice processing failed");
      }
      const data = await res.json();
      setConversation((prev) => {
        if (!prev) return prev;
        const msgs = [...prev.messages];
        for (const m of [data.customer_message, data.ai_message]) {
          if (m && !msgs.some((x) => x.id === m.id)) msgs.push(m);
        }
        return {
          ...prev,
          mode: data.mode || prev.mode,
          ai_turns: data.ai_turns ?? prev.ai_turns,
          ticket: data.ticket || prev.ticket,
          messages: msgs,
        };
      });
      if (data.audio_b64 && autoSpeakRef.current) {
        playBase64Audio(data.audio_b64);
      } else {
        setVoiceStatus("Tap the microphone to speak");
      }
    } catch (err) {
      setError(err.message);
      setVoiceStatus("Tap the microphone to try again");
    } finally {
      setLoading(false);
    }
  };

  const toggleRecording = async () => {
    if (recording && mediaRecorderRef.current) {
      mediaRecorderRef.current.stop();
      setRecording(false);
      if (timerRef.current) clearInterval(timerRef.current);
      return;
    }

    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setError("Microphone recording requires a modern browser over HTTPS or localhost.");
      return;
    }

    setError("");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;

      const preferredMime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : MediaRecorder.isTypeSupported("audio/webm")
        ? "audio/webm"
        : "";

      const recorder = preferredMime
        ? new MediaRecorder(stream, { mimeType: preferredMime })
        : new MediaRecorder(stream);

      chunksRef.current = [];
      recorder.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) chunksRef.current.push(e.data);
      };
      recorder.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        const mime = recorder.mimeType || "audio/webm";
        const blob = new Blob(chunksRef.current, { type: mime });
        uploadRecordedAudio(blob, mime);
      };

      mediaRecorderRef.current = recorder;
      recorder.start();
      setRecording(true);
      setRecordSeconds(0);
      setVoiceStatus("Recording... Tap stop when finished");
      timerRef.current = setInterval(() => {
        setRecordSeconds((s) => s + 1);
      }, 1000);
    } catch (err) {
      setError(
        err.name === "NotAllowedError"
          ? "Microphone permission was denied. Please allow mic access in your browser address bar."
          : `Could not access microphone: ${err.message}`
      );
      setVoiceStatus("Microphone unavailable");
    }
  };

  const escalateToHuman = async () => {
    if (!conversation || conversation.ticket) return;
    setLoading(true);
    setError("");
    try {
      const res = await fetch(`/api/conversations/${conversation.id}/escalate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: "Issue remained unresolved after automated troubleshooting." }),
      });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || "Cannot escalate yet.");
      }
      const data = await res.json();
      setConversation((prev) => (prev ? { ...prev, mode: data.mode, ticket: data.ticket } : prev));
    } catch (err) {
      setError(err.message || "Failed to escalate ticket.");
    } finally {
      setLoading(false);
    }
  };

  const markResolvedByAI = async () => {
    if (!conversation || conversation.mode === "resolved") return;
    setLoading(true);
    try {
      const res = await fetch(`/api/conversations/${conversation.id}/resolve-by-ai`, { method: "POST" });
      const data = await res.json();
      setConversation((prev) => {
        if (!prev) return prev;
        const msgs =
          data.message && !prev.messages.some((m) => m.id === data.message.id)
            ? [...prev.messages, data.message]
            : prev.messages;
        return { ...prev, mode: data.mode, messages: msgs };
      });
    } finally {
      setLoading(false);
    }
  };

  if (!conversation) {
    return (
      <div className="portal-card">
        <form className="start-box" onSubmit={startConversation}>
          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <div className="brand-icon">
              <HeartPulse size={21} />
            </div>
            <div>
              <h2 style={{ fontSize: "1.18rem" }}>MedPulse MD Patient Support</h2>
              <p style={{ fontSize: "0.82rem", color: "var(--muted)" }}>
                Instant help with visits, telehealth, records & Care Coordinator handoff
              </p>
            </div>
          </div>

          <div className="feature-badges">
            <span className="pill sky">Appointments</span>
            <span className="pill sky">Telehealth Video</span>
            <span className="pill sky">Billing & Records</span>
          </div>

          <input
            className="input"
            placeholder="Your Name (e.g., Priya Sharma)"
            value={customerName}
            onChange={(e) => setCustomerName(e.target.value)}
            required
          />
          <input
            className="input"
            type="email"
            placeholder="Email (optional, for visit updates)"
            value={customerEmail}
            onChange={(e) => setCustomerEmail(e.target.value)}
          />
          {error && <div style={{ color: "var(--rose)", fontSize: "0.85rem" }}>{error}</div>}
          <button className="btn btn-primary" type="submit" disabled={loading} style={{ padding: "12px 18px", fontSize: "0.96rem" }}>
            {loading ? "Connecting..." : "Start Chat"}
          </button>
          <div style={{ fontSize: "0.78rem", color: "var(--muted)", textAlign: "center" }}>
            Easy Chat or Voice • Always Here to Help
          </div>
        </form>
      </div>
    );
  }

  const isResolved = conversation.mode === "resolved";
  const isHuman = conversation.mode === "human";
  const minTurns = health?.min_turns_before_escalate ?? 2;
  const aiTurns = conversation.ai_turns ?? 0;
  const canEscalate = aiTurns >= minTurns;

  return (
    <div className="portal-card">
      <div className="portal-header">
        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <span className={`pill ${isResolved ? "green" : isHuman ? "amber" : "sky"}`}>
            {isResolved ? (
              <>Resolved</>
            ) : isHuman ? (
              <>
                <Headphones size={14} /> Care Coordinator Connected
              </>
            ) : (
              <>
                <HeartPulse size={14} /> MedPulse Support
              </>
            )}
          </span>
          {conversation.ticket && (
            <span className="pill rose">
              <TicketIcon size={14} /> {conversation.ticket.ticket_number} ({conversation.ticket.status})
            </span>
          )}
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <button
            type="button"
            className={`btn ${voiceMode ? "btn-primary" : ""}`}
            onClick={() => setVoiceMode((v) => !v)}
            disabled={isResolved}
          >
            <PhoneCall size={15} /> {voiceMode ? "Voice On" : "Speak Instead"}
          </button>

          {!conversation.ticket && !isResolved && aiTurns >= 1 && (
            <button type="button" className="btn btn-success" onClick={markResolvedByAI} disabled={loading}>
              <CheckCircle2 size={15} /> My Issue Is Solved
            </button>
          )}

          {!conversation.ticket && !isResolved && (
            <button
              type="button"
              className="btn btn-warning"
              onClick={escalateToHuman}
              disabled={loading || !canEscalate}
              title={
                canEscalate
                  ? "Still need help? Connect to our hospital staff"
                  : `Let us try helping first (${aiTurns}/${minTurns} steps)`
              }
            >
              <TicketIcon size={15} />
              {canEscalate ? "Still Need Help? Connect to Staff" : `Checking (${aiTurns}/${minTurns})`}
            </button>
          )}

          <button type="button" className="btn" onClick={resetConversation} title="Start New Session">
            <RefreshCw size={15} /> New Session
          </button>
        </div>
      </div>

      <div className="messages-area">
        {conversation.messages.map((msg) => (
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
                {msg.channel === "voice" && (
                  <span className="pill" style={{ padding: "1px 6px", fontSize: "0.68rem" }}>
                    Voice
                  </span>
                )}
              </div>
            )}
            <div className="msg-bubble">{msg.content}</div>
          </div>
        ))}

        {conversation.messages.length <= 1 && !loading && (
          <div className="quick-chips">
            {QUICK_PROMPTS.map((prompt) => (
              <button key={prompt} type="button" className="chip-btn" onClick={() => submitMessageText(prompt)}>
                {prompt}
              </button>
            ))}
          </div>
        )}

        {loading && (
          <div className="typing-indicator">
            <span className="typing-dot" />
            <span className="typing-dot" />
            <span className="typing-dot" />
            <span style={{ marginLeft: 4 }}>MedPulse Support is responding...</span>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      <div className="composer-area">
        {error && <div style={{ color: "#fda4af", fontSize: "0.82rem" }}>{error}</div>}

        {voiceMode && !isResolved && (
          <div className="voice-bar">
            <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
              <button
                type="button"
                className={`mic-btn ${recording ? "listening" : ""}`}
                onClick={toggleRecording}
                disabled={loading}
                title={recording ? "Stop & send recording" : "Start voice recording"}
              >
                {recording ? <Square size={18} /> : <Mic size={20} />}
              </button>
              <div>
                <div style={{ fontWeight: 600, fontSize: "0.88rem" }}>
                  {recording
                    ? `Recording 0:${String(recordSeconds).padStart(2, "0")} — Tap to Send`
                    : "Voice Support"}
                </div>
                <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>{voiceStatus}</div>
              </div>
            </div>
            <button
              type="button"
              className="btn"
              onClick={() => setAutoSpeak((v) => !v)}
              title="Toggle voice playback for replies"
            >
              {autoSpeak ? <Volume2 size={15} /> : <VolumeX size={15} />}
              {autoSpeak ? "Audio On" : "Muted"}
            </button>
          </div>
        )}

        <form className="composer-row" onSubmit={sendTextMessage}>
          <input
            className="input"
            placeholder={
              isResolved
                ? "This session is resolved. Click 'New Session' to start another."
                : isHuman
                ? "Message your Care Coordinator..."
                : "Ask about doctor appointments, telehealth links, lab reports, or billing..."
            }
            value={inputText}
            onChange={(e) => setInputText(e.target.value)}
            disabled={loading || isResolved}
          />
          <button className="btn btn-primary" type="submit" disabled={loading || isResolved || !inputText.trim()}>
            <Send size={16} /> Send
          </button>
        </form>
      </div>
    </div>
  );
}
