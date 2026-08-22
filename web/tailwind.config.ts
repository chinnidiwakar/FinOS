import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: ["class"],
  content: [
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        border: "hsl(var(--border))",
        input: "hsl(var(--input))",
        ring: "hsl(var(--ring))",
        background: "hsl(var(--background))",
        foreground: "hsl(var(--foreground))",
        primary: {
          DEFAULT: "hsl(var(--primary))",
          foreground: "hsl(var(--primary-foreground))",
        },
        secondary: {
          DEFAULT: "hsl(var(--secondary))",
          foreground: "hsl(var(--secondary-foreground))",
        },
        muted: {
          DEFAULT: "hsl(var(--muted))",
          foreground: "hsl(var(--muted-foreground))",
        },
        accent: {
          DEFAULT: "hsl(var(--accent))",
          foreground: "hsl(var(--accent-foreground))",
        },
        destructive: {
          DEFAULT: "hsl(var(--destructive))",
          foreground: "hsl(var(--destructive-foreground))",
        },
        card: {
          DEFAULT: "hsl(var(--card))",
          foreground: "hsl(var(--card-foreground))",
        },
        popover: {
          DEFAULT: "hsl(var(--popover))",
          foreground: "hsl(var(--popover-foreground))",
        },
        positive: "hsl(var(--positive))",
        negative: "hsl(var(--negative))",
      },
      fontFamily: {
        display: ["var(--font-display)", "Georgia", "serif"],
      },
      borderRadius: {
        lg: "var(--radius)",
        md: "calc(var(--radius) - 2px)",
        sm: "calc(var(--radius) - 4px)",
      },
      // Named aliases on top of Tailwind's numeric scale (p-4 etc. still work) —
      // shared vocabulary with mobile's Spacing.kt. See docs/design/tokens.md.
      spacing: {
        xs: "4px",
        sm: "8px",
        md: "16px",
        lg: "24px",
        xl: "32px",
        "2xl": "48px",
      },
      // Warm-tinted (not pure black) elevation scale — see docs/design/tokens.md.
      boxShadow: {
        resting: "0 1px 2px hsl(var(--shadow-color) / 0.06)",
        raised: "0 4px 12px hsl(var(--shadow-color) / 0.10)",
        overlay: "0 8px 24px hsl(var(--shadow-color) / 0.14)",
        modal: "0 16px 40px hsl(var(--shadow-color) / 0.18)",
      },
      transitionDuration: {
        fast: "120ms",
        base: "200ms",
        slow: "320ms",
      },
      // Named by role, matching mobile's Type.kt scale — see docs/design/tokens.md.
      fontSize: {
        display: ["36px", { lineHeight: "42px" }],
        headline: ["23px", { lineHeight: "29px" }],
        kpi: ["24px", { lineHeight: "30px", fontWeight: "700" }],
        title: ["16px", { lineHeight: "22px", fontWeight: "600" }],
        body: ["16px", { lineHeight: "22px" }],
        "body-sm": ["13px", { lineHeight: "18px" }],
        label: ["13px", { lineHeight: "17px", fontWeight: "500" }],
        "label-sm": ["12px", { lineHeight: "15px", fontWeight: "500" }],
      },
    },
  },
  plugins: [],
};

export default config;
