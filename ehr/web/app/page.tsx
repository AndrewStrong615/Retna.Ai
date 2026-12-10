"use client";
// Sign in: password, then a 6-digit authenticator code (enrolled on first sign-in).
import { useState } from "react";
import { api, DEMO, go, HOME, role } from "@/lib/api";

export default function Login() {
  const [email, setEmail] = useState("provider@demo.example");
  const [password, setPassword] = useState("");
  const [pending, setPending] = useState<string | null>(null);
  const [enroll, setEnroll] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [code, setCode] = useState("");
  const [err, setErr] = useState("");

  async function signIn(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    try {
      const r = await api("/auth/login", { body: { email, password }, auth: "" });
      setPending(r.pending_token);
      if (!r.mfa_enrolled) setEnroll(await api("/auth/mfa/enroll", { method: "POST", auth: r.pending_token }));
    } catch (x: any) {
      setErr(x.message);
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
      setErr(x.message);
    }
  }

  return (
    <main style={{ maxWidth: 460 }}>
      <h1>Aetheris EHR</h1>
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
      {err && <p className="bad">{err}</p>}
    </main>
  );
}
