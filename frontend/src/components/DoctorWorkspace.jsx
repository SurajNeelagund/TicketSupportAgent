import React, { useEffect, useRef, useState } from "react";
import {
  FileImage,
  FileText,
  Keyboard,
  Mic,
  Pencil,
  PlusCircle,
  Search,
  Sparkles,
  Square,
  Trash2,
  Upload,
  X,
} from "lucide-react";

export default function DoctorWorkspace({ activeDoctor, doctors = [] }) {
  const [records, setRecords] = useState([]);
  const [search, setSearch] = useState("");
  const [inputMode, setInputMode] = useState("ocr"); // ocr | voice | manual
  const [doctorName, setDoctorName] = useState(activeDoctor?.name || "Dr. Ananya Rao");

  const [selectedFile, setSelectedFile] = useState(null);
  const [previewUrl, setPreviewUrl] = useState("");
  const [extracting, setExtracting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [recording, setRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [error, setError] = useState("");
  const [successMsg, setSuccessMsg] = useState("");
  const [editingId, setEditingId] = useState(null);

  const mediaRecorderRef = useRef(null);
  const streamRef = useRef(null);
  const chunksRef = useRef([]);
  const timerRef = useRef(null);

  const [form, setForm] = useState({
    patient_name: "",
    symptoms: "",
    prescription: "",
    notes: "",
    raw_ocr_text: "",
    source_filename: "",
  });

  useEffect(() => {
    if (activeDoctor?.name) setDoctorName(activeDoctor.name);
  }, [activeDoctor?.name]);

  useEffect(() => {
    fetch("/api/doctor/records")
      .then((r) => (r.ok ? r.json() : []))
      .then(setRecords)
      .catch(() => { });

    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
      if (streamRef.current) streamRef.current.getTracks().forEach((t) => t.stop());
    };
  }, []);

  const handleFileChange = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setSelectedFile(file);
    setPreviewUrl(URL.createObjectURL(file));
    setError("");
    setSuccessMsg("");
  };

  const runOcrExtraction = async () => {
    if (!selectedFile) {
      setError("Please select an image first.");
      return;
    }
    setExtracting(true);
    setError("");
    setSuccessMsg("");
    try {
      const fd = new FormData();
      fd.append("image", selectedFile);
      const res = await fetch("/api/doctor/ocr", { method: "POST", body: fd });
      if (!res.ok) {
        const raw = await res.text();
        let msg = `OCR failed (${res.status})`;
        try {
          msg = JSON.parse(raw).detail || msg;
        } catch {
          if (raw) msg = raw.slice(0, 140);
        }
        throw new Error(msg);
      }
      const data = await res.json();
      setForm({
        patient_name: data.patient_name || "",
        symptoms: data.symptoms || "",
        prescription: data.prescription || "",
        notes: data.notes || "",
        raw_ocr_text: data.raw_text || "",
        source_filename: data.source_filename || selectedFile.name,
      });
      setSuccessMsg("Extracted from image! Review below and click Save Record.");
    } catch (err) {
      setError(err.message);
    } finally {
      setExtracting(false);
    }
  };

  const uploadVoiceDictation = async (blob, mimeType) => {
    if (blob.size < 500) {
      setError("Recording was too short. Please speak clearly and try again.");
      return;
    }
    setExtracting(true);
    setError("");
    setSuccessMsg("");
    try {
      const fd = new FormData();
      const ext = mimeType.includes("mp4") ? "mp4" : "webm";
      fd.append("audio", blob, `dictation.${ext}`);
      const res = await fetch("/api/doctor/voice-record", { method: "POST", body: fd });
      if (!res.ok) {
        const raw = await res.text();
        let msg = `Voice dictation failed (${res.status})`;
        try {
          msg = JSON.parse(raw).detail || msg;
        } catch {
          if (raw) msg = raw.slice(0, 140);
        }
        throw new Error(msg);
      }
      const data = await res.json();
      setForm({
        patient_name: data.patient_name || "",
        symptoms: data.symptoms || "",
        prescription: data.prescription || "",
        notes: data.notes || "",
        raw_ocr_text: data.raw_text || "",
        source_filename: "voice_dictation",
      });
      setSuccessMsg("Voice dictation transcribed! Review below and click Save Record.");
    } catch (err) {
      setError(err.message);
    } finally {
      setExtracting(false);
    }
  };

  const toggleVoiceDictation = async () => {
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
    setSuccessMsg("");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : MediaRecorder.isTypeSupported("audio/webm")
          ? "audio/webm"
          : "";
      const recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      chunksRef.current = [];
      recorder.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) chunksRef.current.push(e.data);
      };
      recorder.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        const m = recorder.mimeType || "audio/webm";
        uploadVoiceDictation(new Blob(chunksRef.current, { type: m }), m);
      };
      mediaRecorderRef.current = recorder;
      recorder.start();
      setRecording(true);
      setRecordSeconds(0);
      timerRef.current = setInterval(() => setRecordSeconds((s) => s + 1), 1000);
    } catch (err) {
      setError(
        err.name === "NotAllowedError"
          ? "Microphone permission denied. Please allow mic access in your browser."
          : `Microphone error: ${err.message}`
      );
    }
  };

  const startEdit = (rec) => {
    setEditingId(rec.id);
    setDoctorName(rec.doctor_name || doctorName);
    setForm({
      patient_name: rec.patient_name || "",
      symptoms: rec.symptoms || "",
      prescription: rec.prescription || "",
      notes: rec.notes || "",
      raw_ocr_text: rec.raw_ocr_text || "",
      source_filename: rec.source_filename || "",
    });
    setInputMode("manual");
    setError("");
    setSuccessMsg(`Editing record for ${rec.patient_name}`);
  };

  const cancelEdit = () => {
    setEditingId(null);
    setForm({
      patient_name: "",
      symptoms: "",
      prescription: "",
      notes: "",
      raw_ocr_text: "",
      source_filename: "",
    });
    setSuccessMsg("");
    setError("");
  };

  const deleteRecord = async (id, patientName) => {
    setError("");
    setSuccessMsg("");
    try {
      const res = await fetch(`/api/doctor/records/${id}`, { method: "DELETE" });
      if (!res.ok) throw new Error("Failed to delete record.");
      setRecords((prev) => prev.filter((r) => r.id !== id));
      if (editingId === id) cancelEdit();
      setSuccessMsg(`Deleted record for ${patientName}.`);
    } catch (err) {
      setError(err.message);
    }
  };

  const saveRecord = async (e) => {
    e.preventDefault();
    if (!form.patient_name.trim()) {
      setError("Please enter the Patient Name.");
      return;
    }
    setSaving(true);
    setError("");
    setSuccessMsg("");
    try {
      const url = editingId ? `/api/doctor/records/${editingId}` : "/api/doctor/records";
      const method = editingId ? "PUT" : "POST";
      const res = await fetch(url, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ doctor_name: doctorName, ...form }),
      });
      if (!res.ok) throw new Error(editingId ? "Failed to update record." : "Failed to save record.");
      const saved = await res.json();
      if (editingId) {
        setRecords((prev) => prev.map((r) => (r.id === saved.id ? saved : r)));
        setEditingId(null);
        setSuccessMsg(`Updated record for ${saved.patient_name}.`);
      } else {
        setRecords((prev) => [saved, ...prev]);
        setSuccessMsg(`Saved record for ${saved.patient_name}. Your Assistant can now reference it in chat.`);
      }
      setForm({
        patient_name: "",
        symptoms: "",
        prescription: "",
        notes: "",
        raw_ocr_text: "",
        source_filename: "",
      });
      setSelectedFile(null);
      setPreviewUrl("");
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };

  const filteredRecords = records.filter((r) => {
    const q = search.toLowerCase();
    return (
      r.patient_name.toLowerCase().includes(q) ||
      r.symptoms.toLowerCase().includes(q) ||
      r.prescription.toLowerCase().includes(q) ||
      r.doctor_name.toLowerCase().includes(q)
    );
  });

  return (
    <div className="workspace-grid">
      {/* Left: Calm 3-Mode Patient Record Creator */}
      <div className="workspace-card">
        <div className="panel-header">
          <div>
            <div style={{ fontWeight: 700, fontSize: "1.02rem" }}>
              {editingId ? "Edit Patient Record" : "New Patient Record"}
            </div>
            <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
              Capture via Image OCR, Voice Dictation, or Text
            </div>
          </div>

          <select
            className="input"
            style={{ maxWidth: 200, padding: "7px 10px", fontSize: "0.84rem" }}
            value={doctorName}
            onChange={(e) => setDoctorName(e.target.value)}
          >
            {doctors.map((d) => (
              <option key={d.id} value={d.name}>
                {d.name}
              </option>
            ))}
          </select>
        </div>

        {/* Clean 2-Mode Switcher (Image OCR or Manual/Voice) */}
        <div className="mode-tabs">
          <button
            type="button"
            className={`mode-tab ${inputMode === "ocr" ? "active" : ""}`}
            onClick={() => setInputMode("ocr")}
          >
            <FileImage size={15} /> Image (OCR)
          </button>
          <button
            type="button"
            className={`mode-tab ${inputMode === "manual" ? "active" : ""}`}
            onClick={() => setInputMode("manual")}
          >
            <Keyboard size={15} /> Text / Voice Entry
          </button>
        </div>

        <form onSubmit={saveRecord} className="workspace-form">
          {inputMode === "ocr" && (
            <div className="capture-box">
              <label className="upload-label">
                <Upload size={16} />
                <span>{selectedFile ? selectedFile.name : "Choose prescription or note image"}</span>
                <input type="file" accept="image/*" onChange={handleFileChange} style={{ display: "none" }} />
              </label>
              <button
                type="button"
                className="btn btn-primary"
                onClick={runOcrExtraction}
                disabled={!selectedFile || extracting}
              >
                <Sparkles size={15} /> {extracting ? "Reading Image..." : "Extract Text"}
              </button>
            </div>
          )}

          {inputMode === "ocr" && previewUrl && (
            <div className="preview-box">
              <img src={previewUrl} alt="Uploaded clinical note" />
            </div>
          )}

          {error && <div style={{ color: "var(--rose)", fontSize: "0.84rem" }}>{error}</div>}
          {successMsg && <div style={{ color: "var(--emerald)", fontSize: "0.84rem", fontWeight: 600 }}>{successMsg}</div>}

          <div className="field-group">
            <label>Patient Name</label>
            <input
              className="input"
              placeholder="e.g., Arjun Nair"
              value={form.patient_name}
              onChange={(e) => setForm({ ...form, patient_name: e.target.value })}
              required
            />
          </div>

          <div className="field-group">
            <label>Symptoms</label>
            <textarea
              className="input"
              rows={2}
              placeholder="Chief complaints and duration"
              value={form.symptoms}
              onChange={(e) => setForm({ ...form, symptoms: e.target.value })}
            />
          </div>

          <div className="field-group">
            <label>Prescription</label>
            <textarea
              className="input"
              rows={2}
              placeholder="Medications, dosage, and frequency"
              value={form.prescription}
              onChange={(e) => setForm({ ...form, prescription: e.target.value })}
            />
          </div>

          <div className="field-group">
            <label>Clinical Notes</label>
            <textarea
              className="input"
              rows={2}
              placeholder="Follow-up instructions or tests"
              value={form.notes}
              onChange={(e) => setForm({ ...form, notes: e.target.value })}
            />
          </div>

          <div className="composer-row">
            <button
              type="button"
              className={`mic-inline ${recording ? "listening" : ""}`}
              onClick={toggleVoiceDictation}
              disabled={extracting || saving}
              title={
                recording
                  ? `Recording 0:${String(recordSeconds).padStart(2, "0")} — Tap to stop & fill form`
                  : "Dictate patient symptoms & prescription by voice"
              }
            >
              {recording ? <Square size={17} /> : <Mic size={18} />}
            </button>
            <button className="btn btn-primary" type="submit" disabled={saving || recording} style={{ flex: 1, padding: "11px 16px" }}>
              <PlusCircle size={16} />
              {recording
                ? `Recording 0:${String(recordSeconds).padStart(2, "0")}... (Tap Mic to Stop)`
                : extracting
                  ? "Transcribing Voice..."
                  : saving
                    ? "Saving..."
                    : editingId
                      ? "Update Patient Record"
                      : "Save Patient Record"}
            </button>
            {editingId && (
              <button type="button" className="btn" onClick={cancelEdit} title="Cancel editing">
                <X size={16} /> Cancel
              </button>
            )}
          </div>
        </form>
      </div>

      {/* Right: Clean Searchable Patient Records */}
      <div className="workspace-card">
        <div className="panel-header">
          <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700, fontSize: "1.02rem" }}>
            <FileText size={18} /> Patient Records ({filteredRecords.length})
          </div>
          <span className="pill green" style={{ fontSize: "0.74rem" }}>
            Synced with Assistant
          </span>
        </div>

        <div style={{ padding: "12px 16px", borderBottom: "1px solid var(--border)", display: "flex", alignItems: "center", gap: 8 }}>
          <Search size={16} color="var(--muted)" />
          <input
            className="input"
            style={{ padding: "8px 12px", fontSize: "0.88rem" }}
            placeholder="Search patient, doctor, symptom, or medication..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>

        <div className="ticket-list" style={{ padding: 14, gap: 10 }}>
          {filteredRecords.length === 0 ? (
            <div style={{ padding: 28, textAlign: "center", color: "var(--muted)", fontSize: "0.9rem" }}>
              No matching patient records found.
            </div>
          ) : (
            filteredRecords.map((rec) => (
              <div key={rec.id} className="record-item">
                <div className="ticket-card-top">
                  <strong style={{ fontSize: "0.98rem" }}>{rec.patient_name}</strong>
                  <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <span className="pill sky" style={{ padding: "3px 9px", fontSize: "0.72rem" }}>
                      {rec.doctor_name}
                    </span>
                    <button
                      type="button"
                      className="btn"
                      style={{ padding: "4px 8px", fontSize: "0.75rem" }}
                      onClick={() => startEdit(rec)}
                      title="Edit record"
                    >
                      <Pencil size={13} />
                    </button>
                    <button
                      type="button"
                      className="btn"
                      style={{ padding: "4px 8px", fontSize: "0.75rem", color: "var(--rose)" }}
                      onClick={() => deleteRecord(rec.id, rec.patient_name)}
                      title="Delete record"
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                </div>
                {rec.symptoms && (
                  <p className="record-line">
                    <strong>Symptoms:</strong> {rec.symptoms}
                  </p>
                )}
                {rec.prescription && (
                  <p className="record-line rx">
                    <strong>Rx:</strong> {rec.prescription}
                  </p>
                )}
                {rec.notes && (
                  <p className="record-line muted">
                    <strong>Notes:</strong> {rec.notes}
                  </p>
                )}
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
