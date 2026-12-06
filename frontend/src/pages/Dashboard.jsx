import { useEffect, useState } from "react";
import { api } from "../api";

export default function Dashboard({ onOpen }) {
  const [rows, setRows] = useState([]);
  useEffect(() => { api("/dashboard/").then(setRows); }, []);
  if (!rows.length) return <p className="card">No active batches yet.</p>;
  return (
    <div className="grid">
      {rows.map((b) => (
        <div className="card" key={b.id}>
          <h2>{b.code} <small>{b.course}</small></h2>
          <p className="muted">{b.faculty || "No faculty"}{b.slot_no ? ` · Slot ${b.slot_no}` : ""}</p>
          <p><b>{b.active_students}</b> active students</p>
          <p>Attendance: <b>{b.attendance_percent ?? "–"}%</b></p>
          <p>Last marked: {b.last_attendance ?? "–"}</p>
          <p>Syllabus: {b.syllabus_done}/{b.syllabus_total}</p>
          <progress max={b.syllabus_total || 1} value={b.syllabus_done} />
          <button className="primary" onClick={() => onOpen(b.id)}>Open</button>
        </div>
      ))}
    </div>
  );
}
