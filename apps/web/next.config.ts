import type { NextConfig } from "next";
import createMDX from "@next/mdx";
import pkg from "./package.json";

const nextConfig: NextConfig = {
  output: "standalone",
  env: {
    // Bake the package version at build time so the footer always shows it,
    // even when NEXT_PUBLIC_GITTO_VERSION is not set via the Dockerfile build arg.
    PACKAGE_VERSION: pkg.version,
  },
  async rewrites() {
    return [{ source: "/auth/:path*", destination: "/api/auth/:path*" }];
  },
};

const withMDX = createMDX({});

export default withMDX(nextConfig);
