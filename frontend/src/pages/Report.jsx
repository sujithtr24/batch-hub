import { useEffect, useState } from "react";
import { api, download } from "../api";

const OVERRIDES = ["", "Transfer", "Drop", "Paused Course", "Not Responded", "Placed", "Completed", "Att. Short"];

export default function Report({ batch }) {
  const [data, setData] = useState(null);
  const load = () => api(`/batches/${batch.id}/report/`).then(setData);
  useEffect(() => { load(); }, [batch.id]);
  if (!data) return null;

  const setOverride = async (r, c, status) => {
    await api(`/batches/${batch.id}/override/`, { method: "POST", body: { enrollment: r.enrollment_id, year: c.year, month: c.month, status } });
    load();
  };
  return (
    <div className="card">
      <div className="bar">
        <b>Master report – {batch.slot} · {batch.code}</b>
        <button onClick={() => download(`/batches/${batch.id}/report/?format=csv`, `${batch.code}-master-report.csv`)}>Export CSV</button>
      </div>
      <p className="muted">Status = automatic from attendance (&gt; 60% Completed, otherwise Att. Short). Use the dropdown to set a manual status (Transfer, Drop…) – it always wins. Overall % = total present ÷ total days.</p>
      <div className="scroll">
        <table>
          <thead><tr><th>Name</th><th>Track</th><th>Overall %</th>{data.months.map((m) => <th key={m.label}>{m.label}</th>)}</tr></thead>
          <tbody>
            {data.rows.map((r) => (
              <tr key={r.enrollment_id}>
                <td>{r.name}{r.note && <small> ({r.note})</small>}{!r.is_active && <small> left: {r.end_reason}</small>}</td><td>{r.track}</td>
                <td><b>{r.overall_percentage ?? "–"}</b></td>
                {r.months.map((c) => (
                  <td key={c.month} title={c.total ? `${c.present}/${c.total} days (${c.percentage}%)` : "no attendance"}>
                    <select className={`st ${c.override ? "manual" : ""}`} value={c.override} onChange={(e) => setOverride(r, c, e.target.value)}>
                      <option value="">{c.auto_status || "–"} (auto)</option>
                      {OVERRIDES.filter(Boolean).map((o) => <option key={o}>{o}</option>)}
                    </select>
                    <small>{c.percentage != null ? `${c.percentage}%` : ""}</small>
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
