import { useEffect, useState } from "react";
import { api } from "../api";

const MODES = ["Offline", "Online", "Recording"];

export default function Students({ batch, me, batches, onChanged }) {
  const [rows, setRows] = useState([]);
  const [showAll, setShowAll] = useState(false);
  const [form, setForm] = useState({ name: "", email: "", phone: "", track: "", mode: "Offline" });
  const [msg, setMsg] = useState("");
  const [history, setHistory] = useState(null);
  const [split, setSplit] = useState(null);
  const [courses, setCourses] = useState([]);
  const [people, setPeople] = useState([]);

  const load = () => api(`/batches/${batch.id}/students/${showAll ? "?all=1" : ""}`).then(setRows);
  useEffect(() => { load(); }, [batch.id, showAll]);
  useEffect(() => {
    if (me.is_manager) {
      api("/courses/").then(setCourses);
      api("/faculty/").then(setPeople);
    }
  }, []);

  const flash = (m) => setMsg(m);
  const add = async (e) => {
    e.preventDefault();
    try {
      await api(`/batches/${batch.id}/students/`, { method: "POST", body: form });
      setForm({ name: "", email: "", phone: "", track: "", mode: "Offline" });
      flash("Student added"); load(); onChanged();
    } catch (x) { flash(x.message); }
  };
  const transfer = async (r, to) => {
    if (!to || !confirm(`Move ${r.name} to ${batches.find((b) => b.id === +to).code}? Attendance in this batch will NOT carry over (it stays on file).`)) return;
    try { await api(`/batches/${batch.id}/transfer/`, { method: "POST", body: { enrollment: r.id, to_batch: +to } }); flash("Transferred"); load(); onChanged(); }
    catch (x) { flash(x.message); }
  };
  const showHistory = async (r) => setHistory({ name: r.name, rows: await api(`/enrollments/${r.id}/history/`) });
  const active = rows.filter((r) => r.is_active);

  const startSplit = () => setSplit({ code: "", course: "", faculty: "", slot_no: "", start_date: "", picked: [] });
  const doSplit = async () => {
    try {
      await api(`/batches/${batch.id}/split/`, { method: "POST", body: {
        code: split.code, course: split.course || null, faculty: split.faculty || null,
        slot_no: split.slot_no ? +split.slot_no : null, start_date: split.start_date || null, enrollments: split.picked } });
      setSplit(null); flash("New batch created. Moved students keep their attendance and marks history."); load(); onChanged();
    } catch (x) { flash(x.message); }
  };

  return (
    <>
      <div className="card">
        <form className="bar" onSubmit={add}>
          <input placeholder="Name *" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <input placeholder="Email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
          <input placeholder="Phone" value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} />
          <input placeholder="Track (DSML / Full Stack…)" value={form.track} onChange={(e) => setForm({ ...form, track: e.target.value })} />
          <select value={form.mode} onChange={(e) => setForm({ ...form, mode: e.target.value })}>{MODES.map((m) => <option key={m}>{m}</option>)}</select>
          <button className="primary">Add student</button>
        </form>
        {msg && <p className="ok">{msg}</p>}
      </div>
      <div className="card">
        <div className="bar">
          <b>{active.length} active students</b>
          <label><input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> Show students who left</label>
          {me.is_manager && <button onClick={startSplit}>Split batch…</button>}
        </div>
        <table>
          <thead><tr><th>#</th><th>Name</th><th>Email</th><th>Track</th><th>Mode</th><th></th></tr></thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={r.id} className={r.is_active ? "" : "muted"}>
                <td>{i + 1}</td><td>{r.name}{!r.is_active && <small> left: {r.end_reason}</small>}</td>
                <td>{r.email}</td><td>{r.track}</td><td>{r.mode}</td>
                <td>
                  <button className="mini" onClick={() => showHistory(r)}>History</button>
                  {me.is_manager && r.is_active && (
                    <select className="mini" value="" onChange={(e) => transfer(r, e.target.value)}>
                      <option value="">Move to…</option>
                      {batches.filter((b) => b.id !== batch.id && b.status === "active").map((b) => <option key={b.id} value={b.id}>{b.code}</option>)}
                    </select>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {history && (
        <div className="card">
          <div className="bar"><b>{history.name} – batches on file</b><button onClick={() => setHistory(null)}>Close</button></div>
          <table>
            <thead><tr><th>Batch</th><th>Attendance</th><th>Status</th><th>History carried?</th></tr></thead>
            <tbody>{history.rows.map((h) => (
              <tr key={h.enrollment}><td>{h.batch}</td><td>{h.present}/{h.total} {h.percentage != null && `(${h.percentage}%)`}</td>
                <td>{h.active ? "Current" : h.end_reason}</td><td>{h.carry_over ? "Yes (split)" : "No"}</td></tr>))}</tbody>
          </table>
        </div>
      )}
      {split && (
        <div className="card">
          <h2>Split {batch.code}</h2>
          <p className="muted">Pick the students who move to the NEW batch. {batch.code} keeps everyone else. Moved students keep their attendance and marks.</p>
          <div className="bar">
            <input placeholder="New batch code (e.g. CAM26-98)" value={split.code} onChange={(e) => setSplit({ ...split, code: e.target.value })} />
            <select value={split.course} onChange={(e) => setSplit({ ...split, course: e.target.value })}>
              <option value="">New course…</option>{courses.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
            <select value={split.faculty} onChange={(e) => setSplit({ ...split, faculty: e.target.value })}>
              <option value="">New mentor…</option>{people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
            <select value={split.slot_no} onChange={(e) => setSplit({ ...split, slot_no: e.target.value })}>
              <option value="">Slot…</option>
              {[1, 2, 3, 4, 5].map((n) => {
                const p = people.find((x) => x.id === +split.faculty);
                const free = !p || p.free_slots.includes(n);
                return <option key={n} value={n} disabled={!free}>Slot {n}{free ? "" : " (taken)"}</option>;
              })}
            </select>
            <input type="date" value={split.start_date} onChange={(e) => setSplit({ ...split, start_date: e.target.value })} />
          </div>
          <div className="picks">
            {active.map((r) => (
              <label key={r.id}><input type="checkbox" checked={split.picked.includes(r.id)}
                onChange={(e) => setSplit({ ...split, picked: e.target.checked ? [...split.picked, r.id] : split.picked.filter((x) => x !== r.id) })} /> {r.name} <small>{r.track}</small></label>
            ))}
          </div>
          <div className="bar">
            <button className="primary" disabled={!split.code || !split.picked.length} onClick={doSplit}>Create batch with {split.picked.length} students</button>
            <button onClick={() => setSplit(null)}>Cancel</button>
          </div>
        </div>
      )}
    </>
  );
}
