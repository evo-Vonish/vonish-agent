import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { installAuthenticatedFetch } from '@/services/auth';
import './index.css';
import App from './App';

installAuthenticatedFetch();

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>
);
