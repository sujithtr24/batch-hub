import { useEffect, useState } from "react";
import { api } from "../api";

export default function Syllabus({ batch }) {
  const [items, setItems] = useState([]);
  const [onlyPending, setOnlyPending] = useState(false);
  useEffect(() => { api(`/batches/${batch.id}/syllabus/`).then(setItems); }, [batch.id]);

  const toggle = async (it) => {
    const done = it.status !== "completed";
    const patch = { status: done ? "completed" : "pending", completed_on: done ? new Date().toLocaleDateString("en-CA") : null };
    const upd = await api(`/syllabus/${it.id}/`, { method: "PATCH", body: patch });
    setItems(items.map((x) => (x.id === it.id ? upd : x)));
  };
  const done = items.filter((i) => i.status === "completed").length;
  const next = items.find((i) => i.status !== "completed");
  let lastModule = null;

  return (
    <div className="card">
      <div className="bar">
        <b>{done}/{items.length} sessions done</b>
        <progress max={items.length || 1} value={done} />
        <label><input type="checkbox" checked={onlyPending} onChange={(e) => setOnlyPending(e.target.checked)} /> Pending only</label>
      </div>
      {next && <p className="ok">Next up: Session {next.session_no} – {next.title}</p>}
      <table>
        <tbody>
          {items.filter((i) => !onlyPending || i.status !== "completed").map((it) => {
            const head = it.module !== lastModule ? <tr key={`m${it.id}`}><th colSpan={4}>{it.module}</th></tr> : null;
            lastModule = it.module;
            return [head,
              <tr key={it.id} className={it.status === "completed" ? "done" : ""}>
                <td>S{it.session_no}</td><td>{it.title}</td><td>{it.completed_on || ""}</td>
                <td><button className="mini" onClick={() => toggle(it)}>{it.status === "completed" ? "Undo" : "Mark done"}</button></td>
              </tr>];
          })}
        </tbody>
      </table>
    </div>
  );
}
