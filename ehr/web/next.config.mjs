// The browser only talks to this Next.js server; /api/* is forwarded to FastAPI,
// so no CORS and one origin to put behind TLS.
// NEXT_PUBLIC_DEMO=1 builds the public demo instead: a static site (out/) with a fake backend in the
// browser (lib/demo.ts), served by GitHub Pages under NEXT_PUBLIC_BASE_PATH.
const API = process.env.API_URL || "http://localhost:8000";
const demo = process.env.NEXT_PUBLIC_DEMO === "1";
export default demo
  ? { output: "export", trailingSlash: true, basePath: process.env.NEXT_PUBLIC_BASE_PATH || "" }
  : { // A page of its own, cut off from other sites: only then may the speech engine use more than one processor core (the wait after Stop). Nothing is loaded from elsewhere.
      async headers() { return [{ source: "/:path*", headers: [{ key: "Cross-Origin-Opener-Policy", value: "same-origin" }, { key: "Cross-Origin-Embedder-Policy", value: "require-corp" }] }]; },
      async rewrites() { return [{ source: "/api/:path*", destination: `${API}/:path*` }]; } };
