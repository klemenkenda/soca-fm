import '@fontsource-variable/public-sans/wght.css';
import './tokens.css';
import './i18n';

import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { createBrowserRouter } from 'react-router';

import { createApp } from './app';
import { initTheme } from './hooks';
import { PAGES } from './pages';
import { reloadAfterUpdate } from './reload';

reloadAfterUpdate();
initTheme();
const basename = import.meta.env.BASE_URL.replace(/\/$/, '') || '/';
const { element } = createApp(PAGES, (routes) => createBrowserRouter(routes, { basename }));
createRoot(document.getElementById('root')!).render(<StrictMode>{element}</StrictMode>);
