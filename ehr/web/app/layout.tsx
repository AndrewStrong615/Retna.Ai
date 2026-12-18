import "./globals.css";
import type { Metadata, Viewport } from "next";
import Script from "next/script";
import { Inter, JetBrains_Mono } from "next/font/google";
import { BASE, DEMO } from "@/lib/api";

export const metadata: Metadata = { title: "Aetheris EHR", manifest: BASE + "/manifest.webmanifest", icons: BASE + "/icon.svg" };
export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#0f3d5c" };

// Fonts are downloaded at build time and served with the app (no request to Google from the browser), so every
// computer shows the same letters. Inter for everything, JetBrains Mono for times, codes and numbers in columns.
const sans = Inter({ subsets: ["latin"], variable: "--font-sans", display: "swap" });
const mono = JetBrains_Mono({ subsets: ["latin"], variable: "--font-mono", display: "swap" });

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${sans.variable} ${mono.variable}`}>
      <body>
        <div className="demo">{DEMO ? "DEMO: runs only in your browser with made-up patients. No server, nothing is sent or billed." : "DEV SCAFFOLD: synthetic patients only, not for real patient data"}</div>
        {children}
        <Script id="sw">{`if ("serviceWorker" in navigator) navigator.serviceWorker.register("${BASE}/sw.js");`}</Script>
      </body>
    </html>
  );
}
