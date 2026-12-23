// The new authenticator key, as a picture to scan and as text to type. Drawn here from the key: nothing is sent anywhere for it.
import qrcode from "qrcode-generator";

export function Authenticator({ secret, uri }: { secret: string; uri: string }) {
  const q = qrcode(0, "M"); q.addData(uri); q.make();
  const n = q.getModuleCount(), at = [...Array(n).keys()];
  return (
    <>
      <svg viewBox={`-4 -4 ${n + 8} ${n + 8}`} role="img" aria-label="QR code for your authenticator app" shapeRendering="crispEdges" data-testid="qr"
        style={{ display: "block", width: 190, margin: "0 auto 10px", background: "#fff" }}>
        <path d={at.flatMap((y) => at.filter((x) => q.isDark(y, x)).map((x) => `M${x} ${y}h1v1h-1z`)).join("")} fill="#000" /></svg>
      <details><summary className="sm" style={{ color: "var(--link)", textDecoration: "underline" }}>Cannot scan? Type this key instead</summary><pre>{secret}</pre></details>
      <p className="sm"><a href={uri}>On this phone already? Open the authenticator app</a></p>
    </>);
}

/** Why the two password boxes cannot be sent yet, or "" (the server has the last word on what is too easy). */
export const passwordHint = (a: string, b: string) => (a.length < 12 ? "At least 12 characters. A few words that have nothing to do with each other are strong and easy to remember."
  : a !== b ? "The two do not match yet." : "");

export function NewPassword({ a, b, set }: { a: string; b: string; set: (a: string, b: string) => void }) {
  return (
    <>
      <label>New password<input type="password" required minLength={12} maxLength={200} value={a} onChange={(e) => set(e.target.value, b)} autoComplete="new-password" /></label>
      <label style={{ marginTop: 12 }}>The same again<input type="password" required maxLength={200} value={b} onChange={(e) => set(a, e.target.value)} autoComplete="new-password" /></label>
      {(a || b) && passwordHint(a, b) ? <p className="muted sm" style={{ margin: "6px 0 0" }}>{passwordHint(a, b)}</p> : null}
    </>);
}
