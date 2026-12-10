// The browser only talks to this Next.js server; /api/* is forwarded to FastAPI,
// so no CORS and one origin to put behind TLS.
const API = process.env.API_URL || "http://localhost:8000";
export default {
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API}/:path*` }];
  },
};
