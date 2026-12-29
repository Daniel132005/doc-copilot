import type { Metadata } from "next";
import "./globals.css";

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
    <html lang="es" suppressHydrationWarning>
      <body className="min-h-screen bg-slate-950 text-slate-100 antialiased" suppressHydrationWarning>
        {children}
      </body>
    </html>
  );
}
