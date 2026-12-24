import { createRoot } from 'react-dom/client';
import { ErrorBoundary } from './components/ErrorBoundary';
import { UltronPage } from './pages/UltronPage';
import './index.css';

createRoot(document.getElementById('root')!).render(
  <ErrorBoundary>
    <UltronPage />
  </ErrorBoundary>,
);
