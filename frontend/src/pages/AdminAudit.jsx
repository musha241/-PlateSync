import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Empty, Msg } from "../ui.jsx";

const LABELS = {
  login: "User log",
  update: "Update history",
};

const formatTime = (value) => new Date(value).toLocaleString(undefined, {
  year: "numeric",
  month: "short",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

const formatAction = (action) => action
  .split("_")
  .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
  .join(" ");

export default function AdminAudit() {
  const [category, setCategory] = useState("login");
  const [logs, setLogs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    api(`/admin/audit?category=${category}`)
      .then((result) => {
        if (active) setLogs(result);
      })
      .catch((err) => {
        if (active) setError(err.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [category]);

  return (
    <>
      <h2>Admin audit history</h2>
      <p className="hint">Only administrators can view account sign-ins and application updates.</p>
      <div className="audit-tabs" aria-label="Audit history type">
        {Object.entries(LABELS).map(([value, label]) => (
          <button
            key={value}
            type="button"
            className={category === value ? "active" : ""}
            aria-pressed={category === value}
            onClick={() => setCategory(value)}
          >
            {label}
          </button>
        ))}
      </div>
      <section className="panel audit-panel">
        <h3>{LABELS[category]}</h3>
        <Msg text={error} />
        {loading ? <p>Loading audit history…</p> : logs.length === 0 ? (
          <Empty>No {category === "login" ? "sign-in" : "update"} records yet.</Empty>
        ) : (
          <div className="scroll">
            <table className="audit-table">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>User</th>
                  <th>Action</th>
                  <th>Target</th>
                  <th>Details</th>
                  <th>IP address</th>
                </tr>
              </thead>
              <tbody>
                {logs.map((log) => (
                  <tr key={log.id}>
                    <td>{formatTime(log.created_at)}</td>
                    <td>
                      <strong>{log.actor_name || log.actor_username || "Unknown"}</strong>
                      {log.actor_username && <small>@{log.actor_username}</small>}
                    </td>
                    <td>{formatAction(log.action)}</td>
                    <td>{log.target || "—"}</td>
                    <td>
                      {Object.keys(log.details || {}).length
                        ? <code className="audit-details">{JSON.stringify(log.details)}</code>
                        : "—"}
                    </td>
                    <td>{log.ip_address || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
