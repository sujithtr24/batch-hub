import { useEffect, useState } from "react";
import { api } from "../api";

const SECTIONS = ["Slots", "Batches", "Faculty", "Courses", "Holidays"];

export default function Admin({ me, onChanged }) {
  const [sec, setSec] = useState("Slots");
  return (
    <>
      <div className="bar">{SECTIONS.map((s) => <button key={s} className={sec === s ? "on" : ""} onClick={() => setSec(s)}>{s}</button>)}</div>
      {sec === "Slots" && <Slots />}
      {sec === "Batches" && <Batches onChanged={onChanged} />}
      {sec === "Faculty" && <Faculty />}
      {sec === "Courses" && <Courses />}
      {sec === "Holidays" && <Holidays />}
    </>
  );
}

function Slots() {
  const [g, setG] = useState(null);
  useEffect(() => { api("/slot-grid/").then(setG); }, []);
  if (!g) return null;
  return (
    <div className="card scroll">
      <h2>Faculty × slot</h2>
      <table>
        <thead><tr><th>Faculty</th>{Object.entries(g.slots).map(([n, t]) => <th key={n}>Slot {n}<small>{t.start}–{t.end}</small></th>)}</tr></thead>
        <tbody>{g.rows.map((r) => (
          <tr key={r.faculty}><td>{r.name}</td>
            {Object.keys(g.slots).map((n) => {
              const c = r.slots[n];
              return <td key={n} className={c ? "busy" : "free"}>{c ? <>{c.code}<small>{c.course} · {c.students} students</small></> : "free"}</td>;
            })}</tr>))}</tbody>
      </table>
    </div>
  );
}

function Batches({ onChanged }) {
  const [courses, setCourses] = useState([]);
  const [people, setPeople] = useState([]);
  const [list, setList] = useState([]);
  const [f, setF] = useState({ code: "", course: "", faculty: "", slot_no: "", start_date: "" });
  const [msg, setMsg] = useState("");
  const load = () => { api("/courses/").then(setCourses); api("/faculty/").then(setPeople); api("/batches/").then(setList); };
  useEffect(load, []);
  const person = people.find((p) => p.id === +f.faculty);
  const create = async () => {
    try {
      await api("/batches/", { method: "POST", body: { code: f.code, course: f.course || null, faculty: f.faculty || null, slot_no: f.slot_no ? +f.slot_no : null, start_date: f.start_date || null } });
      setF({ code: "", course: "", faculty: "", slot_no: "", start_date: "" }); setMsg("Batch created with the course syllabus copied in"); load(); onChanged();
    } catch (e) { setMsg(e.message); }
  };
  const patch = async (b, body) => { try { await api(`/batches/${b.id}/`, { method: "PATCH", body }); load(); onChanged(); } catch (e) { setMsg(e.message); } };
  return (
    <>
      <div className="card">
        <h2>New batch</h2>
        <div className="bar">
          <input placeholder="Batch code (CAM26-99)" value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} />
          <select value={f.course} onChange={(e) => setF({ ...f, course: e.target.value })}><option value="">Course…</option>{courses.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.duration_months} mo)</option>)}</select>
          <select value={f.faculty} onChange={(e) => setF({ ...f, faculty: e.target.value })}><option value="">Faculty…</option>{people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
          <select value={f.slot_no} onChange={(e) => setF({ ...f, slot_no: e.target.value })}>
            <option value="">Slot…</option>
            {[1, 2, 3, 4, 5].map((n) => { const free = !person || person.free_slots.includes(n); return <option key={n} value={n} disabled={!free}>Slot {n}{free ? "" : " (taken)"}</option>; })}</select>
          <input type="date" value={f.start_date} onChange={(e) => setF({ ...f, start_date: e.target.value })} />
          <button className="primary" disabled={!f.code} onClick={create}>Create</button>
        </div>
        {msg && <p className="ok">{msg}</p>}
        <p className="muted">The end date is set from the course duration. Faculty can then add students to the batch themselves.</p>
      </div>
      <div className="card scroll">
        <table>
          <thead><tr><th>Batch</th><th>Course</th><th>Faculty</th><th>Slot</th><th>Start → end</th><th>Students</th><th>Status</th></tr></thead>
          <tbody>{list.map((b) => (
            <tr key={b.id}>
              <td>{b.code}{b.parent_code && <small>split from {b.parent_code}</small>}</td><td>{b.course_name}</td>
              <td><select value={b.faculty || ""} onChange={(e) => patch(b, { faculty: e.target.value || null })}><option value="">–</option>{people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></td>
              <td>{b.slot_label}</td><td>{b.start_date} → {b.end_date}</td><td>{b.student_count}</td>
              <td><select value={b.status} onChange={(e) => patch(b, { status: e.target.value })}><option value="active">Active</option><option value="completed">Completed</option></select></td>
            </tr>))}</tbody>
        </table>
        <p className="muted">Marking a batch Completed frees its faculty slot for a new batch.</p>
      </div>
    </>
  );
}

function Faculty() {
  const [list, setList] = useState([]);
  const [f, setF] = useState({ name: "", username: "", password: "", role: "faculty" });
  const [msg, setMsg] = useState("");
  const [temp, setTemp] = useState(null);
  const load = () => api("/faculty/").then(setList);
  useEffect(() => { load(); }, []);
  const create = async () => {
    try { await api("/faculty/", { method: "POST", body: f }); setF({ name: "", username: "", password: "", role: "faculty" }); setMsg("Login created"); load(); }
    catch (e) { setMsg(e.message); }
  };
  const reset = async (p) => {
    if (!confirm(`Issue a temporary password for ${p.name}? Their current password will stop working.`)) return;
    try {
      setTemp(await api(`/faculty/${p.id}/reset-password/`, { method: "POST" }));
      load();
    } catch (e) { setMsg(e.message); }
  };
  const pending = list.filter((p) => p.reset_requested);
  return (
    <>
      <div className="card">
        <h2>Add faculty login</h2>
        <div className="bar">
          <input placeholder="Full name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
          <input placeholder="Username" value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} />
          <input placeholder="Password (min 8)" type="password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} />
          <select value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}><option value="faculty">Faculty</option><option value="lead">Operational Lead</option><option value="tech_head">Technical Head</option></select>
          <button className="primary" disabled={!f.username || !f.password} onClick={create}>Create</button>
        </div>
        {msg && <p className="ok">{msg}</p>}
      </div>
      {temp && (
        <div className="card">
          <b>Temporary password for {temp.username}:</b> <code className="temp">{temp.temporary_password}</code>
          <p className="muted">Shown only once. Give it to them in person or by phone. They must choose a new password at their next sign-in.</p>
          <button onClick={() => setTemp(null)}>Done</button>
        </div>
      )}
      {pending.length > 0 && <p className="err">Password reset requested by: {pending.map((p) => p.name).join(", ")}</p>}
      <div className="card">
        <table><thead><tr><th>Name</th><th>Username</th><th>Role</th><th>Active batches</th><th>Free slots</th><th></th></tr></thead>
          <tbody>{list.map((p) => (
            <tr key={p.id}><td>{p.name}</td><td>{p.username}</td><td>{p.role}</td><td>{p.active_batches}</td><td>{p.free_slots.join(", ") || "none"}</td>
              <td>{p.reset_requested && <small className="err">requested</small>}<button className="mini" onClick={() => reset(p)}>Reset password</button></td></tr>))}</tbody></table>
      </div>
    </>
  );
}

function Courses() {
  const [list, setList] = useState([]);
  const [f, setF] = useState({ name: "", duration_months: 6 });
  const load = () => api("/courses/").then(setList);
  useEffect(() => { load(); }, []);
  const add = async () => { await api("/courses/", { method: "POST", body: f }); setF({ name: "", duration_months: 6 }); load(); };
  const setDur = async (c, v) => { await api(`/courses/${c.id}/`, { method: "PATCH", body: { duration_months: +v } }); load(); };
  return (
    <div className="card">
      <div className="bar">
        <input placeholder="New course name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
        <input type="number" style={{ width: 70 }} value={f.duration_months} onChange={(e) => setF({ ...f, duration_months: e.target.value })} /> months
        <button className="primary" disabled={!f.name} onClick={add}>Add course</button>
      </div>
      <table><thead><tr><th>Course</th><th>Duration (months)</th><th>Master syllabus sessions</th></tr></thead>
        <tbody>{list.map((c) => <tr key={c.id}><td>{c.name}</td>
          <td><input type="number" style={{ width: 70 }} defaultValue={c.duration_months} onBlur={(e) => +e.target.value !== c.duration_months && setDur(c, e.target.value)} /></td>
          <td>{c.session_count}</td></tr>)}</tbody></table>
    </div>
  );
}

function Holidays() {
  const [list, setList] = useState([]);
  const [f, setF] = useState({ date: "", name: "" });
  const load = () => api("/holidays/").then(setList);
  useEffect(() => { load(); }, []);
  const add = async () => { await api("/holidays/", { method: "POST", body: f }); setF({ date: "", name: "" }); load(); };
  const del = async (h) => { await api(`/holidays/${h.id}/`, { method: "DELETE" }); load(); };
  return (
    <div className="card">
      <div className="bar">
        <input type="date" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} />
        <input placeholder="Holiday name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
        <button className="primary" disabled={!f.date} onClick={add}>Add holiday</button>
      </div>
      <table><tbody>{list.map((h) => <tr key={h.id}><td>{h.date}</td><td>{h.name}</td><td><button className="mini" onClick={() => del(h)}>Remove</button></td></tr>)}</tbody></table>
      <p className="muted">Attendance cannot be taken on these dates. Everything else counts as a class day.</p>
    </div>
  );
}
