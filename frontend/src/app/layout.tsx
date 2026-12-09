import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "FinSentinel — NIFTY 50 Research & Portfolio Risk Platform",
  description:
    "Academic multi-agent financial research and deterministic portfolio risk analysis platform focused on NIFTY 50.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-slate-950 text-slate-100 antialiased">
        {children}
      </body>
    </html>
  );
}
