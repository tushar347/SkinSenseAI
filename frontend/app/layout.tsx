import type { Metadata } from "next";
import "./styles.css";

export const metadata: Metadata = {
  title: "SkinSense AI",
  description: "An uncertainty-aware skin awareness workspace.",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
