"use client";
// Sign in: password, then a 6-digit authenticator code (enrolled on first sign-in).
import { useEffect, useState } from "react";
import { api, DEMO, go, HOME, qs, role } from "@/lib/api";

export default function Login() {
  const [email, setEmail] = useState("provider@demo.example");
  const [password, setPassword] = useState("");
  const [pending, setPending] = useState<string | null>(null);
  const [enroll, setEnroll] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [code, setCode] = useState("");
  const [err, setErr] = useState("");
  const [ended, setEnded] = useState(false);
  useEffect(() => setEnded(qs("ended") === "1"), []);

  // The server's words, made actionable. 429 = too many attempts (the same answer for every account, real or not).
  const explain = (x: any, step: "password" | "code") =>
    x?.status === 429
      ? "Too many sign-in attempts. Wait 15 minutes, or ask a clinic admin to unlock your account."
      : x?.status === 401 && step === "code"
        ? "Code not accepted. Enter the newest code from your authenticator app (each code works once)."
        : x.message;

  async function signIn(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    try {
      const r = await api("/auth/login", { body: { email, password }, auth: "" });
      setPending(r.pending_token);
      if (!r.mfa_enrolled) setEnroll(await api("/auth/mfa/enroll", { method: "POST", auth: r.pending_token }));
    } catch (x: any) {
      setErr(explain(x, "password"));
    }
  }

  async function verify(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    try {
      const r = await api("/auth/mfa/verify", { body: { code }, auth: pending! });
      sessionStorage.setItem("token", r.access_token);
      go(HOME[role() ?? "provider"]);
    } catch (x: any) {
      setErr(explain(x, "code"));
    }
  }

  const top = (step: string) => <div className="cardtop"><span className="logo" aria-hidden="true" /><b>Aetheris</b><span className="muted sm">{step}</span></div>;
  return (
    <main className="signin">
      <h1 className="sr">Aetheris EHR</h1>
      {ended && !pending && <p className="msg warn" role="status">Your session ended (signed out, timed out or ended from another device). Sign in again.{qs("lost") === "1" && " What was on the page and not saved yet is gone: check the visit you were working on."}</p>}
      {!pending ? (
        <form className="card" onSubmit={signIn}>
          {top("Step 1 of 2")}
          <h2 className="ttl">Sign in</h2>
          <p className="muted lead">Use your clinic email and password. A 6-digit code from your authenticator comes next.</p>
          <label>Email<input value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" /></label>
          <label style={{ marginTop: 12 }}>Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" /></label>
          <button className="primary big" style={{ width: "100%", marginTop: 16 }}>Continue <kbd>↵</kbd></button>
          <p className="muted sm" style={{ marginTop: 16 }}>Demo accounts: frontdesk@, technician@, provider@, biller@, admin@demo.example, password demo-password-1234.{DEMO && " In this demo any password and any 6-digit code work."}</p>
        </form>
      ) : (
        <form className="card" onSubmit={verify}>
          {top("Step 2 of 2")}
          {enroll ? (
            <>
              <h2 className="ttl">Set up your authenticator</h2>
              <p className="muted lead">Every account uses a second factor. Add this key to an authenticator app (or open the link on this device), then enter the 6-digit code.</p>
              <pre>{enroll.secret}</pre>
              <p><a href={enroll.otpauth_uri}>Open in authenticator app</a></p>
            </>
          ) : <><h2 className="ttl">Enter your code</h2><p className="muted lead">Open your authenticator app and type the 6-digit code for <b style={{ color: "var(--ink)" }}>{email}</b>.</p></>}
          <label>6-digit code<input className="otp" inputMode="numeric" pattern="\d{6}" maxLength={6} value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code" autoFocus /></label>
          <button className="primary big" style={{ width: "100%", marginTop: 14 }}>Sign in <kbd>↵</kbd></button>
          <div className="muted sm" style={{ marginTop: 16, display: "flex", justifyContent: "space-between" }}><span>5 wrong codes lock the account for 15 min</span></div>
        </form>
      )}
      {err && <p className="bad" role="alert">{err}</p>}
    </main>
  );
}
