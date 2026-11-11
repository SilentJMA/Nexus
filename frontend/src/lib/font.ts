import localFont from "next/font/local";

// Inter, bundled (src/fonts, SIL Open Font License): the build and the browser
// fetch nothing from a font host.
export const inter = localFont({
  src: "../fonts/inter-latin-wght-normal.woff2",
  weight: "100 900",
  style: "normal",
  display: "swap",
  variable: "--font-inter",
});
