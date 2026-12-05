import "./globals.css";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Singapore Haze Prediction",
  description: "Hourly updated PSI forecast for Singapore with 72h econometric predictions.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
