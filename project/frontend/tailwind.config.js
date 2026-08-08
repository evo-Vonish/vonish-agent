/** @type {import('tailwindcss').Config} */
export default {
  darkMode: ['class'],
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        background: '#17181B',
        surface: { DEFAULT: '#101113', hover: '#1C1D20', elevated: '#242528' },
        border: { DEFAULT: '#2A2A2C', hover: '#3A3733' },
        foreground: { DEFAULT: '#EAE5DA', muted: '#B9B3A6', subtle: '#817B70' },
        primary: { DEFAULT: '#E3A455', hover: '#F0B96B', muted: '#3A2A12' },
        success: '#56F28C', warning: '#D7B95A', error: '#FF6B7D', info: '#E3A455', thinking: '#E3A455',
        card: { DEFAULT: '#101113', foreground: '#EAE5DA' },
        popover: { DEFAULT: '#1C1D20', foreground: '#EAE5DA' },
        secondary: { DEFAULT: '#1C1D20', foreground: '#EAE5DA' },
        muted: { DEFAULT: '#1C1D20', foreground: '#B9B3A6' },
        accent: { DEFAULT: '#3A2A12', foreground: '#E3A455' },
        destructive: { DEFAULT: '#FF6B7D', foreground: '#EAE5DA' },
        ring: '#E3A455',
        input: '#2A2926',
      },
      borderRadius: {
        sm: '4px',
        DEFAULT: '6px',
        md: '8px',
        lg: '10px',
        xl: '12px',
        '2xl': '16px',
        '3xl': '20px',
        pill: '9999px',
      },
    },
  },
  plugins: [require('tailwindcss-animate')],
}
