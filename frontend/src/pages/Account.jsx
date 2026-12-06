import { useState } from "react";
import { api, setToken } from "../api";

export default function Account({ me, forced, onDone }) {
  const [f, setF] = useState({ current: "", next: "", again: "" });
  const [msg, setMsg] = useState({ text: "", ok: false });

  const submit = async (e) => {
    e.preventDefault();
    if (f.next !== f.again) return setMsg({ text: "The two new passwords do not match", ok: false });
    try {
      const r = await api("/auth/change-password/", { method: "POST", body: { current: f.current, new: f.next } });
      setToken(r.token); // the old token is revoked on the server
      setF({ current: "", next: "", again: "" });
      setMsg({ text: "Password changed", ok: true });
      onDone?.();
    } catch (x) { setMsg({ text: x.message, ok: false }); }
  };

  return (
    <form className={`card ${forced ? "login" : ""}`} style={forced ? {} : { maxWidth: 380 }} onSubmit={submit}>
      <h2>{forced ? "Choose a new password" : "Change password"}</h2>
      {forced && <p className="muted">You signed in with a temporary password. Set your own to continue.</p>}
      <input type="password" placeholder={forced ? "Temporary password" : "Current password"} autoComplete="current-password"
        value={f.current} onChange={(e) => setF({ ...f, current: e.target.value })} />
      <input type="password" placeholder="New password (min 8)" autoComplete="new-password"
        value={f.next} onChange={(e) => setF({ ...f, next: e.target.value })} />
      <input type="password" placeholder="Repeat new password" autoComplete="new-password"
        value={f.again} onChange={(e) => setF({ ...f, again: e.target.value })} />
      {msg.text && <p className={msg.ok ? "ok" : "err"}>{msg.text}</p>}
      <button className="primary" disabled={!f.current || !f.next}>Change password</button>
      {forced && <button type="button" onClick={() => { setToken(null); window.location.reload(); }}>Sign out</button>}
    </form>
  );
}
