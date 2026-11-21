import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  // jsdom defaults to no viewport size, which trips the app's narrow-screen
  // media queries and hides the desktop canvas during tests.
  test: { environmentOptions: { jsdom: { viewport: { width: 1440, height: 900 } } } },
})
