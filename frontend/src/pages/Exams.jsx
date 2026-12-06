import { useEffect, useState } from "react";
import { api } from "../api";

const blankCrit = () => ({ group: "Technical", name: "", max_marks: 5 });

export default function Exams({ batch }) {
  const [exams, setExams] = useState([]);
  const [sel, setSel] = useState(null);
  const [data, setData] = useState(null);
  const [summary, setSummary] = useState(null);
  const [templates, setTemplates] = useState([]);
  const [msg, setMsg] = useState("");
  const [form, setForm] = useState({ name: "", date: "", kind: "weekly", max_marks: 25, template: "" });
  const [crit, setCrit] = useState([]);
  const [saveTpl, setSaveTpl] = useState(false);

  const loadExams = () => api(`/batches/${batch.id}/exams/`).then((e) => { setExams(e); setSel((cur) => cur ?? (e.length ? e[e.length - 1].id : null)); });
  const loadSummary = () => api(`/batches/${batch.id}/exam-summary/`).then(setSummary);
  useEffect(() => { loadExams(); loadSummary(); api("/mock-templates/").then(setTemplates); }, [batch.id]);
  useEffect(() => { if (sel) api(`/exams/${sel}/marks/`).then(setData); }, [sel]);

  const pickTemplate = (id) => {
    setForm({ ...form, template: id });
    const t = templates.find((x) => x.id === +id);
    setCrit(t ? t.criteria.map((c) => ({ ...c })) : []);
  };
  const total = crit.reduce((a, c) => a + (+c.max_marks || 0), 0);

  const create = async () => {
    try {
      const body = { name: form.name, date: form.date || null, kind: form.kind };
      if (form.kind === "weekly") body.max_marks = form.max_marks;
      else body.criteria = crit;
      if (form.kind === "mock" && saveTpl) await api("/mock-templates/", { method: "POST", body: { name: form.name, criteria: crit } });
      const ex = await api(`/batches/${batch.id}/exams/`, { method: "POST", body });
      setForm({ ...form, name: "" }); setMsg("Exam created");
      await loadExams(); setSel(ex.id); loadSummary(); api("/mock-templates/").then(setTemplates);
    } catch (e) { setMsg(e.message); }
  };
  const save = async () => {
    try {
      await api(`/exams/${sel}/marks/`, { method: "POST", body: { records: data.rows.map((r) => ({ enrollment: r.enrollment, marks: r.marks, absent: r.absent, criteria: r.criteria })) } });
      setMsg("Marks saved"); loadSummary();
    } catch (e) { setMsg(e.message); }
  };
  const edit = (i, patch) => setData({ ...data, rows: data.rows.map((r, j) => (j === i ? { ...r, ...patch } : r)) });
  const exam = data?.exam;

  return (
    <>
      <div className="card">
        <h2>New exam</h2>
        <div className="bar">
          <select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
            <option value="weekly">Weekly exam</option><option value="mock">Mock interview</option></select>
          <input placeholder="Exam name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <input type="date" value={form.date} onChange={(e) => setForm({ ...form, date: e.target.value })} />
          {form.kind === "weekly" && <label>Out of <input type="number" style={{ width: 70 }} value={form.max_marks} onChange={(e) => setForm({ ...form, max_marks: e.target.value })} /></label>}
          {form.kind === "mock" && (
            <select value={form.template} onChange={(e) => pickTemplate(e.target.value)}>
              <option value="">Start from a template…</option>
              {templates.map((t) => <option key={t.id} value={t.id}>{t.name}{t.created_by ? ` – ${t.created_by}` : ""}</option>)}</select>)}
        </div>
        {form.kind === "mock" && (
          <>
            <table>
              <thead><tr><th>Group</th><th>Criterion</th><th>Max</th><th></th></tr></thead>
              <tbody>{crit.map((c, i) => (
                <tr key={i}>
                  <td><input list="groups" value={c.group} onChange={(e) => setCrit(crit.map((x, j) => (j === i ? { ...x, group: e.target.value } : x)))} /></td>
                  <td><input value={c.name} onChange={(e) => setCrit(crit.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} /></td>
                  <td><input type="number" style={{ width: 70 }} value={c.max_marks} onChange={(e) => setCrit(crit.map((x, j) => (j === i ? { ...x, max_marks: e.target.value } : x)))} /></td>
                  <td><button className="mini" onClick={() => setCrit(crit.filter((_, j) => j !== i))}>✕</button></td>
                </tr>))}</tbody>
            </table>
            <datalist id="groups"><option>Technical</option><option>Communication</option></datalist>
            <div className="bar">
              <button onClick={() => setCrit([...crit, blankCrit()])}>+ Criterion</button>
              <span className="muted">Total: {total}</span>
              <label><input type="checkbox" checked={saveTpl} onChange={(e) => setSaveTpl(e.target.checked)} /> Save as template for other faculty</label>
            </div>
          </>
        )}
        <div className="bar"><button className="primary" disabled={!form.name || (form.kind === "mock" && !crit.length)} onClick={create}>Create exam</button>{msg && <span className="ok">{msg}</span>}</div>
      </div>

      <div className="card">
        <div className="bar">
          <select value={sel || ""} onChange={(e) => setSel(+e.target.value)}>
            {exams.map((e) => <option key={e.id} value={e.id}>{e.name} ({e.kind}, {e.date || "no date"}) /{+e.max_marks}</option>)}</select>
        </div>
        {exam && (
          <>
            <table>
              <thead><tr><th>Name</th>
                {exam.kind === "weekly" ? <th>Marks (/{+exam.max_marks})</th>
                  : exam.criteria.map((c) => <th key={c.id}>{c.group}<small>{c.name} /{+c.max_marks}</small></th>)}
                <th>Absent</th></tr></thead>
              <tbody>
                {data.rows.map((r, i) => (
                  <tr key={r.enrollment}>
                    <td>{r.name}</td>
                    {exam.kind === "weekly"
                      ? <td><input type="number" step="0.5" min="0" max={exam.max_marks} disabled={r.absent} value={r.marks ?? ""} onChange={(e) => edit(i, { marks: e.target.value === "" ? null : e.target.value })} /></td>
                      : exam.criteria.map((c) => (
                        <td key={c.id}><input type="number" step="0.5" min="0" max={c.max_marks} disabled={r.absent} style={{ width: 70 }} value={r.criteria[c.id] ?? ""}
                          onChange={(e) => edit(i, { criteria: { ...r.criteria, [c.id]: e.target.value } })} /></td>))}
                    <td><input type="checkbox" checked={r.absent} onChange={(e) => edit(i, { absent: e.target.checked, marks: null, criteria: {} })} /></td>
                  </tr>))}
              </tbody>
            </table>
            <div className="bar"><button className="primary" onClick={save}>Save marks</button></div>
          </>
        )}
      </div>

      {summary && summary.exams.length > 0 && (
        <div className="card">
          <h2>Averages &amp; ranks</h2>
          <div className="scroll"><table>
            <thead><tr><th>Rank</th><th>Name</th>{summary.exams.map((e) => <th key={e.id}>{e.name}<small>/{+e.max_marks}</small></th>)}<th>Avg %</th></tr></thead>
            <tbody>
              {[...summary.rows].sort((a, b) => (a.rank ?? 9999) - (b.rank ?? 9999)).map((r) => (
                <tr key={r.enrollment} className={r.active ? "" : "muted"}>
                  <td>{r.rank ?? "–"}</td><td>{r.name}</td>
                  {r.cells.map((c) => (
                    <td key={c.exam}>{c.absent ? "Abs" : c.marks ?? ""}
                      {c.groups && Object.keys(c.groups).length > 0 && <small>{Object.entries(c.groups).map(([g, v]) => `${g[0]}:${v}`).join(" ")}</small>}</td>))}
                  <td><b>{r.average_percent ?? "–"}</b></td>
                </tr>))}
            </tbody>
          </table></div>
        </div>
      )}
    </>
  );
}
