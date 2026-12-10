import type { Metadata } from "next";

import { AppShell } from "@/components/shell/AppShell";
import "./globals.css";

export const metadata: Metadata = {
  title: "FinSentinel — NIFTY 50 Research & Risk Analysis",
  description:
    "Academic financial research platform displaying persisted news disclosures, extracted financial events, and local FinBERT sentiment analytics.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-[#F8FAFC] text-[#0F172A] antialiased">
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
