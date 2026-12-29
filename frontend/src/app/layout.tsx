import type { Metadata } from "next";
import { JetBrains_Mono, Plus_Jakarta_Sans } from "next/font/google";
import "./globals.css";

const plusJakarta = Plus_Jakarta_Sans({
  subsets: ["latin"],
  variable: "--font-sans",
  display: "swap",
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "DocCopilot — Copiloto Normativo con RAG Verificable",
  description:
    "Consulta normativa contable, fiscal y laboral con búsqueda híbrida, citas verificables y guardrails anti-alucinación.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="es"
      className={`${plusJakarta.variable} ${jetbrainsMono.variable}`}
      suppressHydrationWarning
    >
      <body
        className="min-h-screen bg-[#09090b] font-sans text-zinc-100 antialiased selection:bg-teal-400/25 selection:text-teal-100"
        suppressHydrationWarning
      >
        {children}
      </body>
    </html>
  );
}
