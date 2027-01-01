import { Analytics } from "@vercel/analytics/next";
import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import type { ReactNode } from "react";

import { CANONICAL_URL, siteUrl } from "@/lib/site";
import { paletteCss } from "@/theme/palettes";
import "./globals.css";

// Atkinson Hyperlegible Next (SIL OFL 1.1), made for low-vision readers. Self-hosted from
// the npm package: no request to a font service, at build or in the browser.
const atkinson = localFont({
  src: "../../node_modules/@fontsource-variable/atkinson-hyperlegible-next/files/atkinson-hyperlegible-next-latin-wght-normal.woff2",
  weight: "200 800",
  display: "swap",
  variable: "--font-atkinson",
});

export const metadata: Metadata = {
  metadataBase: siteUrl(),
  title: "NoticeNav: don't lose your benefits over a letter (in development)",
  description:
    "NoticeNav is an app in development that explains confusing letters in plain words, starting with Medicaid and SNAP renewal notices, and helps you get the form right. Tell us what would help.",
  // Absolute, so previews and links with ?utm_source= or ?theme= all name the one page.
  alternates: { canonical: CANONICAL_URL },
  openGraph: {
    url: CANONICAL_URL,
    siteName: "NoticeNav",
    title: "NoticeNav (in development)",
    description: "Don't lose your benefits over a letter. Understand any confusing letter.",
    type: "website",
  },
  // The picture itself comes from opengraph-image.tsx and twitter-image.tsx.
  twitter: {
    card: "summary_large_image",
    title: "NoticeNav (in development)",
    description: "Don't lose your benefits over a letter. Understand any confusing letter.",
  },
};

export const viewport: Viewport = { width: "device-width", initialScale: 1 };

// Vercel Web Analytics is cookie-free and served from this site's own domain. It is only
// added on Vercel (VERCEL=1 at build), so local and CI builds load no analytics at all.
const onVercel = process.env.VERCEL === "1";

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={atkinson.variable}>
      <head>
        <style>{paletteCss()}</style>
      </head>
      <body>
        {children}
        {onVercel ? <Analytics /> : null}
      </body>
    </html>
  );
}
