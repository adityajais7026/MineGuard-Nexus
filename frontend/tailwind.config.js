/** @type {import('tailwindcss').Config} */
export default {
  darkMode: ["class"],
  content: [
    "./index.html",
    "./src/**/*.{ts,tsx}",
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Noto Sans"', 'system-ui', '-apple-system', 'BlinkMacSystemFont', '"Segoe UI"', 'Roboto', 'sans-serif'],
      },
      colors: {
        navy: {
          950: '#0B172A',
          900: '#0F223D',
          800: '#163156',
          700: '#1E4273',
          600: '#275591',
          100: '#E8EEF5',
          50: '#F3F6FA',
        },
        industrial: {
          orange: '#C25E00',
          'orange-hover': '#A34F00',
          'orange-light': '#FFF4EB',
          'orange-border': '#F2C9A0',
        },
        surface: {
          canvas: '#F3F4F6',
          card: '#FFFFFF',
          muted: '#F8FAFC',
          border: '#D5DCE4',
        },
        status: {
          compliant: '#156534',
          'compliant-bg': '#EAF6EE',
          warning: '#9A5B00',
          'warning-bg': '#FEF5E6',
          critical: '#B42318',
          'critical-bg': '#FDECEC',
          info: '#1D4ED8',
          'info-bg': '#EFF6FF',
        },
      },
      borderRadius: {
        sm: '2px',
        DEFAULT: '4px',
        md: '6px',
        lg: '8px',
      },
    },
  },
  plugins: [require("tailwindcss-animate")],
}
