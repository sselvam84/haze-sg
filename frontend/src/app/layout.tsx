import "./globals.css";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "haze.sg — Singapore Haze Forecast",
  description: "Hourly updated PSI forecast for Singapore with 72h econometric predictions.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
