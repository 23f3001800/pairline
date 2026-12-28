import type { NextConfig } from 'next';

const nextConfig: NextConfig = {
  // A static site: hosted from S3 + CloudFront later; the token comes from
  // the Pairline call server, not from a Next.js API route.
  output: 'export',
  images: { unoptimized: true },
};

export default nextConfig;
