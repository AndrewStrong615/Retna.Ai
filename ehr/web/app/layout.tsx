import "./globals.css";
import type { Metadata, Viewport } from "next";
import Script from "next/script";
import { BASE, DEMO } from "@/lib/api";

export const metadata: Metadata = { title: "Aetheris EHR", manifest: BASE + "/manifest.webmanifest", icons: BASE + "/icon.svg" };
export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#0f3d5c" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <div className="demo">{DEMO ? "DEMO: runs only in your browser with made-up patients. No server, nothing is sent or billed." : "DEV SCAFFOLD: synthetic patients only, not for real patient data"}</div>
        {children}
        <Script id="sw">{`if ("serviceWorker" in navigator) navigator.serviceWorker.register("${BASE}/sw.js");`}</Script>
      </body>
    </html>
  );
}
