import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "FinOS",
    short_name: "FinOS",
    description: "Personal finance system",
    start_url: "/",
    display: "standalone",
    background_color: "#f7f6f2",
    theme_color: "#1e8f62",
    icons: [
      { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png" },
      // Full-bleed rounded square doubles as maskable — content is centered
      // with enough padding to survive the safe-zone crop.
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
