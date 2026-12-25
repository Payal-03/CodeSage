/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        paper: '#F5F1E7',
        surface: '#FFFDF7',
        ink: '#24221F',
        muted: '#716A5D',
        butter: '#F0D66B',
        pink: '#E9C5CC',
        'muted-blue': '#C9D9E9',
        sage: '#D2E2CF',
        border: '#D8D0C2',
        code: '#252923',
      },
      fontFamily: {
        display: ['"Bebas Neue"', '"Oswald"', 'sans-serif'],
        body: ['"DM Sans"', 'sans-serif'],
        mono: ['"IBM Plex Mono"', 'monospace'],
      },
      boxShadow: {
        sticky: '2px 3px 0 #D8D0C2',
      },
    },
  },
  plugins: [],
}
