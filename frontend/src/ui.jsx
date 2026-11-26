import { fmt } from "./api.js";
export const Msg = ({ text, ok }) => (text ? <p className={ok ? "msg ok" : "msg error"} role="alert">{text}</p> : null);
export const Stat = ({ label, value, tone, hint }) => (
  <div className="stat">
    <span className="stat-label">{label}</span>
    <span className={"stat-value " + (tone || "")}>{value}</span>
    {hint && <span className="stat-hint">{hint}</span>}
  </div>
);
export const Money = ({ v }) => <span className={"num " + (v < 0 ? "neg" : "")}>৳ {fmt(v)}</span>;
export const Empty = ({ children }) => <p className="empty">{children}</p>;
