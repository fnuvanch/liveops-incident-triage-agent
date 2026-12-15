import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "LiveOps v2.0 — Autonomous SRE War-Room & Safety Firewall",
  description:
    "Multi-agent incident triage war-room with deterministic safety firewall, adversarial critic, multi-model arena, and human-in-the-loop approval workflows.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        <link
          href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap"
          rel="stylesheet"
        />
      </head>
      <body className="min-h-screen war-room-grid-bg text-slate-200 antialiased selection:bg-sky-500/30 selection:text-sky-100">
        {children}
      </body>
    </html>
  );
}
