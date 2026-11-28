import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.jsx'
import { AuthProvider } from './auth/AuthContext.jsx'
import { apiConfig } from './services/apiConfig.js'


createRoot(document.getElementById('root')).render(
  <StrictMode>
    <AuthProvider enabled={apiConfig.authEnabled}>
      <App />
    </AuthProvider>
  </StrictMode>,
)
