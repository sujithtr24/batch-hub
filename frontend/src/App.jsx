import { useEffect, useState } from "react";
import { api, getToken, setToken } from "./api";
import Dashboard from "./pages/Dashboard";
import Attendance from "./pages/Attendance";
import Students from "./pages/Students";
import Syllabus from "./pages/Syllabus";
import Exams from "./pages/Exams";
import Report from "./pages/Report";
import Admin from "./pages/Admin";
import Account from "./pages/Account";

const BATCH_TABS = [
  ["attendance", "Attendance", Attendance],
  ["students", "Students", Students],
  ["syllabus", "Syllabus", Syllabus],
  ["exams", "Exams", Exams],
  ["report", "Monthly report", Report],
];

function Login({ onDone }) {
  const [f, setF] = useState({ username: "", password: "" });
  const [err, setErr] = useState("");
  const [forgot, setForgot] = useState(false);
  const [info, setInfo] = useState("");
  const submit = async (e) => {
    e.preventDefault();
    try {
      const r = await api("/auth/login/", { method: "POST", body: f });
      setToken(r.token);
      onDone();
    } catch (x) { setErr(x.message); }
  };
  const sendForgot = async (e) => {
    e.preventDefault();
    setErr("");
    try {
      const r = await api("/auth/forgot/", { method: "POST", body: { username: f.username } });
      setInfo(r.detail);
    } catch (x) { setErr(x.message); }
  };
  if (forgot) {
    return (
      <form className="card login" onSubmit={sendForgot}>
        <h1>Forgot password</h1>
        <p className="muted">Enter your username. The Operational Lead will be notified and will give you a temporary password.</p>
        <input placeholder="Username" value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} />
        {info && <p className="ok">{info}</p>}
        {err && <p className="err">{err}</p>}
        <button className="primary" disabled={!f.username || !!info}>Send request</button>
        <button type="button" onClick={() => { setForgot(false); setInfo(""); setErr(""); }}>Back to sign in</button>
      </form>
    );
  }
  return (
    <form className="card login" onSubmit={submit}>
      <h1>Camerin Batch Hub</h1>
      <input placeholder="Username" value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} />
      <input placeholder="Password" type="password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} />
      {err && <p className="err">{err}</p>}
      <button className="primary">Sign in</button>
      <button type="button" className="link" onClick={() => { setForgot(true); setErr(""); }}>Forgot password?</button>
    </form>
  );
}

const ROLE = { tech_head: "Technical Head", lead: "Operational Lead", faculty: "Faculty" };

export default function App() {
  const [authed, setAuthed] = useState(!!getToken());
  const [me, setMe] = useState(null);
  const [batches, setBatches] = useState([]);
  const [batchId, setBatchId] = useState(null);
  const [tab, setTab] = useState("dashboard");

  const loadBatches = () => api("/batches/").then((b) => {
    setBatches(b);
    setBatchId((cur) => (b.find((x) => x.id === cur) ? cur : b[0]?.id ?? null));
  });
  const loadMe = () => api("/me/").then(setMe);
  useEffect(() => {
    if (!authed) return;
    loadMe().then(() => loadBatches()).catch(() => {});
  }, [authed]);

  if (!authed) return <Login onDone={() => setAuthed(true)} />;
  if (!me) return null;
  if (me.must_change_password) return <Account me={me} forced onDone={() => { loadMe(); loadBatches(); }} />;
  const batch = batches.find((b) => b.id === batchId);
  const Page = BATCH_TABS.find((t) => t[0] === tab)?.[2];
  const active = batches.filter((b) => b.status === "active");

  return (
    <div className="app">
      <header>
        <h1>Camerin Batch Hub</h1>
        <span className="muted">{me.name} · {ROLE[me.role]}</span>
        <select value={batchId || ""} onChange={(e) => setBatchId(+e.target.value)}>
          {[...active, ...batches.filter((b) => b.status !== "active")].map((b) => (
            <option key={b.id} value={b.id}>
              {b.code}{b.slot_no ? ` · Slot ${b.slot_no}` : ""}{me.is_manager && b.faculty_name ? ` · ${b.faculty_name}` : ""}{b.status !== "active" ? " (done)" : ""}
            </option>
          ))}
        </select>
        <button onClick={() => setTab("account")}>Change password</button>
        <button onClick={() => { setToken(null); setAuthed(false); setMe(null); }}>Sign out</button>
      </header>
      <nav>
        <button className={tab === "dashboard" ? "on" : ""} onClick={() => setTab("dashboard")}>Overview</button>
        {BATCH_TABS.map(([k, label]) => (
          <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{label}</button>
        ))}
        {me.is_manager && <button className={tab === "admin" ? "on" : ""} onClick={() => setTab("admin")}>Admin</button>}
      </nav>
      <main>
        {tab === "dashboard" && <Dashboard onOpen={(id) => { setBatchId(id); setTab("attendance"); }} />}
        {tab === "admin" && <Admin me={me} onChanged={loadBatches} />}
        {tab === "account" && <Account me={me} />}
        {Page && (batch
          ? <Page key={`${tab}-${batch.id}`} batch={batch} me={me} batches={batches} onChanged={loadBatches} />
          : <p className="card">No batch assigned to you yet. Ask the Operational Lead to create one.</p>)}
      </main>
    </div>
  );
}
