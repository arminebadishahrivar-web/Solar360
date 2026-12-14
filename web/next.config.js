/** @type {import('next').NextConfig} */
module.exports = {
  output: 'standalone',
  // No rewrites: app/api/[...path]/route.ts proxies to the backend at RUNTIME.
  // A rewrite would freeze API_URL at build time, so changing it in .env
  // would silently have no effect on a prebuilt image.
};
