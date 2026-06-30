/** @type {import('tailwindcss').Config} */
export default {
  darkMode: ['class'],
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        background: '#0F0F12',
        surface: { DEFAULT: '#181818', hover: '#252526', elevated: '#323238' },
        border: { DEFAULT: '#3E3E42', hover: '#56565C' },
        foreground: { DEFAULT: '#E0E0E0', muted: '#A8A8A8', subtle: '#727272' },
        primary: { DEFAULT: '#8FF6D2', hover: '#B9FFE8', muted: '#1A3D32' },
        success: '#56F28C', warning: '#D7B95A', error: '#B85A50', info: '#8FF6D2', thinking: '#8FF6D2',
        card: { DEFAULT: '#181818', foreground: '#E0E0E0' },
        popover: { DEFAULT: '#252526', foreground: '#E0E0E0' },
        secondary: { DEFAULT: '#252526', foreground: '#E0E0E0' },
        muted: { DEFAULT: '#252526', foreground: '#A8A8A8' },
        accent: { DEFAULT: '#1A3D32', foreground: '#8FF6D2' },
        destructive: { DEFAULT: '#B85A50', foreground: '#E0E0E0' },
        ring: '#8FF6D2',
        input: '#3D383F',
      },
      borderRadius: { sm: '2px', DEFAULT: '4px', md: '6px', lg: '8px', xl: '8px', pill: '9999px' },
    },
  },
  plugins: [require('tailwindcss-animate')],
}
