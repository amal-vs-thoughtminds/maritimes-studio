import type { Metadata } from "next";
import { Inter } from "next/font/google";

import { Shell } from "@/components/shell";
import "./globals.css";

const inter = Inter({ subsets: ["latin"], variable: "--font-inter" });

export const metadata: Metadata = { title: "Maritime Agent Studio", description: "Build, govern and ship maritime AI agents with any model." };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={inter.variable}>
      <body><Shell>{children}</Shell></body>
    </html>
  );
}
