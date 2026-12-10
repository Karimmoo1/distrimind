import { IBM_Plex_Sans, IBM_Plex_Sans_Arabic } from "next/font/google";
import "./globals.css";
import Nav from "../components/Nav";

// IBM Plex Sans for Latin text; Arabic letters fall back to IBM Plex Sans
// Arabic (see --font-sans in globals.css). next/font downloads the files at
// build time and serves them from this app, so the browser never calls Google.
const plex = IBM_Plex_Sans({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  display: "swap",
  variable: "--font-plex",
});

const plexArabic = IBM_Plex_Sans_Arabic({
  subsets: ["arabic"],
  weight: ["400", "500", "600"],
  display: "swap",
  variable: "--font-plex-arabic",
});

export const metadata = {
  title: "DistriMind Web Console",
  description: "Role-aware retail and distribution operations console",
};

export default function RootLayout({ children }) {
  return (
    <html lang="en" className={`${plex.variable} ${plexArabic.variable}`}>
      <body>
        <div className="app">
          <Nav />
          <div className="app-content">{children}</div>
        </div>
      </body>
    </html>
  );
}
