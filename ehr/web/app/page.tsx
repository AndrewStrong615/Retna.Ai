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

  return (
    <main className="signin">
      <h1><span className="logo" aria-hidden="true" />Aetheris EHR</h1>
      {ended && !pending && <p className="msg warn" role="status">Your session ended (signed out, timed out or ended from another device). Sign in again.</p>}
      {!pending ? (
        <form className="card" onSubmit={signIn}>
          <label>Email<input value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" /></label>
          <p />
          <label>Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" /></label>
          <p />
          <button className="primary big" style={{ width: "100%" }}>Continue</button>
          <p className="muted">Demo accounts: frontdesk@, technician@, provider@, biller@, admin@demo.example, password demo-password-1234.{DEMO && " In this demo any password and any 6-digit code work."}</p>
        </form>
      ) : (
        <form className="card" onSubmit={verify}>
          {enroll && (
            <>
              <h2>Set up your authenticator</h2>
              <p className="muted">Every account uses a second factor. Add this key to an authenticator app (or open the link on this device), then enter the 6-digit code.</p>
              <pre>{enroll.secret}</pre>
              <p><a href={enroll.otpauth_uri}>Open in authenticator app</a></p>
            </>
          )}
          <label>6-digit code<input inputMode="numeric" pattern="\d{6}" maxLength={6} value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code" autoFocus /></label>
          <p />
          <button className="primary big" style={{ width: "100%" }}>Sign in</button>
        </form>
      )}
      {err && <p className="bad" role="alert">{err}</p>}
    </main>
  );
}
