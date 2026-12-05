/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: {
          900: "#0f172a",
          700: "#334155",
          500: "#64748b",
        },
        brand: {
          50: "#eef7f4",
          100: "#d6ece5",
          200: "#aed9cc",
          300: "#7ec0ad",
          400: "#4fa48c",
          500: "#2f8871",
          600: "#226d5b",
          700: "#1d5749",
          800: "#19463c",
          900: "#153a32",
        },
        sand: {
          50: "#fbf9f5",
          100: "#f4efe6",
          200: "#e9e0cf",
        },
        warn: {
          50: "#fff7ed",
          100: "#ffedd5",
          500: "#ea580c",
          600: "#c2410c",
          700: "#9a3412",
        },
      },
      fontFamily: {
        sans: [
          "Inter",
          "ui-sans-serif",
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "Roboto",
          "sans-serif",
        ],
      },
      boxShadow: {
        card: "0 1px 2px rgba(15,23,42,.04), 0 8px 24px -12px rgba(15,23,42,.18)",
      },
    },
  },
  plugins: [],
};
