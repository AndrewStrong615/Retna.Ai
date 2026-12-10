import "./globals.css";
import type { Metadata, Viewport } from "next";
import Script from "next/script";

export const metadata: Metadata = { title: "Aetheris EHR", manifest: "/manifest.webmanifest", icons: "/icon.svg" };
export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#0f3d5c" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <div className="demo">DEV SCAFFOLD: synthetic patients only, not for real patient data</div>
        {children}
        <Script id="sw">{`if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js");`}</Script>
      </body>
    </html>
  );
}
