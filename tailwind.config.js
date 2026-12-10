/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: 'class',
  content: ['./index.html', './static/js/**/*.js'],
  theme: {
    extend: {
      colors: {
        oled: '#000000',
        panel: '#05080e',
        panelHover: '#0b111e',
        surface: '#0f172a',
        borderDark: '#162238',
        neonCyan: '#00f3ff',
        neonAmber: '#ffaa00',
        neonGreen: '#00ff66',
        neonPink: '#ff0055',
        neonPurple: '#b026ff',
        isodark: '#121214',
        isopanel: '#1c1c20',
        isocard: '#25252a',
        isoborder: '#2e2e38',
        teamA: { DEFAULT: '#2dd4bf', dark: '#115e59', glow: 'rgba(45, 212, 191, 0.15)' },
        teamB: { DEFAULT: '#fbbf24', dark: '#78350f', glow: 'rgba(251, 191, 36, 0.15)' }
      },
      fontFamily: {
        sans: ['Inter', 'Segoe UI', 'Arial', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'Consolas', 'monospace'],
        display: ['"Space Grotesk"', 'Segoe UI', 'Arial', 'sans-serif']
      },
      boxShadow: {
        'neon-cyan': '0 0 16px rgba(0, 243, 255, 0.45)',
        'neon-cyan-lg': '0 0 30px rgba(0, 243, 255, 0.65)',
        'neon-amber': '0 0 16px rgba(255, 170, 0, 0.45)',
        'neon-green': '0 0 16px rgba(0, 255, 102, 0.45)',
        'neon-pink': '0 0 16px rgba(255, 0, 85, 0.45)',
        'inner-glow': 'inset 0 0 15px rgba(0, 243, 255, 0.2)'
      }
    }
  },
  plugins: []
};
