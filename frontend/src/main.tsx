import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import axios from 'axios'
import './index.css'
import App from './App.tsx'
import { API_BASE_URL } from './config.ts'

// All axios calls in the app use paths relative to this URL
axios.defaults.baseURL = API_BASE_URL

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
