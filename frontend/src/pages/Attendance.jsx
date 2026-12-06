import { useEffect, useState } from "react";
import { api } from "../api";

const today = () => new Date().toLocaleDateString("en-CA");
const NEXT = { "": "P", P: "L", L: "A", A: "" };

export default function Attendance({ batch }) {
  const [date, setDate] = useState(today());
  const [rows, setRows] = useState([]);
  const [msg, setMsg] = useState("");
  const [holiday, setHoliday] = useState(null);

  useEffect(() => {
    api(`/batches/${batch.id}/attendance/?date=${date}`).then((d) => { setRows(d.rows); setHoliday(d.holiday); });
    setMsg("");
  }, [batch.id, date]);

  const set = (i, status) => setRows(rows.map((r, j) => (j === i ? { ...r, status } : r)));
  const all = (status) => setRows(rows.map((r) => ({ ...r, status })));
  const save = async () => {
    try {
      await api(`/batches/${batch.id}/attendance/`, {
        method: "POST", body: { date, records: rows.map((r) => ({ enrollment: r.enrollment, status: r.status })) },
      });
      setMsg(`Saved ${rows.length} students for ${date}`);
    } catch (e) { setMsg(e.message); }
  };
  const count = (s) => rows.filter((r) => r.status === s).length;

  return (
    <div className="card">
      <div className="bar">
        <input type="date" max={today()} value={date} onChange={(e) => setDate(e.target.value)} />
        <button onClick={() => all("P")}>All present</button>
        <button onClick={() => all("")}>Clear</button>
        <span className="muted">P {count("P")} · L {count("L")} · A {count("A")} · unmarked {count("")}</span>
        <button className="primary" disabled={!!holiday} onClick={save}>Save</button>
      </div>
      {holiday && <p className="err">{date} is a holiday: {holiday}. Attendance is not taken.</p>}
      {msg && <p className="ok">{msg}</p>}
      <table>
        <thead><tr><th>#</th><th>Name</th><th>Mode</th><th>Status</th></tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.enrollment}>
              <td>{i + 1}</td><td>{r.name}</td><td>{r.mode}</td>
              <td>
                <button className={`pill s-${r.status || "none"}`} onClick={() => set(i, NEXT[r.status])}>
                  {r.status || "–"}
                </button>
                {["P", "L", "A"].map((s) => (
                  <button key={s} className="mini" onClick={() => set(i, s)}>{s}</button>
                ))}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted">Tap the status pill to cycle – → P → L → A. Late counts as present.</p>
    </div>
  );
}
