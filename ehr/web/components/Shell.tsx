"use client";
// Top bar for every signed-in page: the role's areas only (a receptionist never sees exam controls,
// a physician never sees billing setup), the current user's role, sign out.
import { useEffect, useState } from "react";
import { BASE, DEMO, go, link, NAV, role, type Role } from "@/lib/api";

export function Shell({ title, children, wide }: { title?: string; children: React.ReactNode; wide?: boolean }) {
  const [me, setMe] = useState<Role | null>(null);
  const [here, setHere] = useState("");
  useEffect(() => { setMe(role()); setHere(location.pathname.replace(BASE, "").replace(/\/$/, "")); }, []);
  return (
    <>
      <nav className="topbar">
        <b className="brand">Aetheris</b>
        {me && NAV[me].map(([href, label]) => (
          <a key={href} href={link(href)} className={here === href ? "on" : ""}>{label}</a>
        ))}
        <span style={{ flex: 1 }} />
        {me && <span className="muted">{me === "frontdesk" ? "front desk" : me}</span>}
        {DEMO && <button className="link" onClick={() => confirm("Reset the demo to its starting patients?") && (localStorage.removeItem("aetheris-demo-v2"), location.reload())}>Reset demo</button>}
        <button className="link" onClick={() => (sessionStorage.clear(), go("/"))}>Sign out</button>
      </nav>
      <main className={wide ? "wide" : ""}>
        {title && <h1>{title}</h1>}
        {children}
      </main>
    </>
  );
}

export function Msg({ m }: { m: { text: string; cls: string } | null }) {
  return m ? <p className={"msg " + m.cls} role={m.cls === "bad" ? "alert" : "status"}>{m.text}</p> : null;
}

export const EYE = (e?: string | null) => (e && e !== "NA" ? <span className="eye">{e}</span> : null);
export const day = (s?: string | null) => (s ? String(s).slice(0, 10) : "");
