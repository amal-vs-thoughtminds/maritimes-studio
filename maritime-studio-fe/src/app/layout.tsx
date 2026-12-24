import type { Metadata } from "next";
import { Inter } from "next/font/google";

import { INTRO_SCRIPT } from "@/components/intro";
import { Shell } from "@/components/shell";
import "./globals.css";

const inter = Inter({ subsets: ["latin"], variable: "--font-inter" });

export const metadata: Metadata = { title: "Acqua Forge · Maritime agent studio", description: "Build, govern and ship maritime AI agents with any model." };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={inter.variable} suppressHydrationWarning>
      <head><script dangerouslySetInnerHTML={{ __html: INTRO_SCRIPT }} /></head>
      <body><Shell>{children}</Shell></body>
    </html>
  );
}
