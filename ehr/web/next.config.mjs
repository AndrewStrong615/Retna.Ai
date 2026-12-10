// The browser only talks to this Next.js server; /api/* is forwarded to FastAPI,
// so no CORS and one origin to put behind TLS.
// NEXT_PUBLIC_DEMO=1 builds the public demo instead: a static site (out/) with a fake backend in the
// browser (lib/demo.ts), served by GitHub Pages under NEXT_PUBLIC_BASE_PATH.
const API = process.env.API_URL || "http://localhost:8000";
const demo = process.env.NEXT_PUBLIC_DEMO === "1";
export default demo
  ? { output: "export", trailingSlash: true, basePath: process.env.NEXT_PUBLIC_BASE_PATH || "" }
  : { async rewrites() { return [{ source: "/api/:path*", destination: `${API}/:path*` }]; } };
