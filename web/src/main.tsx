import { createRoot } from 'react-dom/client'
import '@ui-sdk/core/web.css'
import './style.css'
import { App } from './App'

createRoot(document.getElementById('root')!).render(<App />)
