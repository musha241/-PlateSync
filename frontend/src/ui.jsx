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
export const Copyright = ({ className = "" }) => (
  <div className={`copyright ${className}`}>
    <div>
      © {new Date().getFullYear()} PlateSync. Developed by MD ABU MUSHA RONY{" "}
      <a className="facebook-link" href="https://www.facebook.com/rony.swe2026" target="_blank" rel="noopener noreferrer" aria-label="Connect with MD Abu Musha Rony on Facebook">
        <svg viewBox="0 0 32 32" aria-hidden="true">
          <circle cx="16" cy="16" r="16" fill="#1877f2" />
          <path fill="#fff" d="M18.2 27v-9.9h3.3l.5-3.9h-3.8v-2.5c0-1.1.3-1.8 1.9-1.8h2V5.4c-.4 0-1.7-.2-3.2-.2-3.2 0-5.3 2-5.3 5.5v2.5h-3.5v3.9h3.5V27z" />
        </svg>
      </a>
    </div>
    <div>Only contributor: Promed Chandra Das{" "}
      <a className="linkedin-link" href="https://www.linkedin.com/in/promedchandradas4/" target="_blank" rel="noopener noreferrer" aria-label="View Promed Chandra Das on LinkedIn">
      <svg className="linkedin-icon" viewBox="0 0 24 24" aria-hidden="true">
        <rect width="24" height="24" rx="4" fill="#0a66c2" />
        <path fill="#fff" d="M6.4 9.1h2.5v8H6.4zm1.2-4a1.5 1.5 0 1 1 0 3 1.5 1.5 0 0 1 0-3m2.8 4h2.4v1.1h.1c.3-.6 1.1-1.3 2.4-1.3 2.6 0 3.1 1.7 3.1 3.8v4.4h-2.5v-3.9c0-.9 0-2-1.3-2s-1.5 1-1.5 1.9v4h-2.5z" />
      </svg>
      </a>
    </div>
    <div>Department of Software Engineering</div>
    <div>Daffodil International University</div>
  </div>
);
