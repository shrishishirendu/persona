/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Turns off the /_next/image optimizer. Next 14.2.x has unpatched critical
  // advisories in it (AVIF/SVG RCE); the app only uses one static logo, so
  // nothing is lost. Revisit after the Next 15.5 upgrade (ARCHITECTURE.md A9).
  images: { unoptimized: true },
};

export default nextConfig;
