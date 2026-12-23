import '@fontsource-variable/public-sans/wght.css';
import './tokens.css';

import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { createBrowserRouter } from 'react-router';

import { createApp } from './app';
import { initTheme } from './hooks';
import { firstLanguage } from './i18n';
import { PAGES } from './pages';
import { reloadAfterUpdate } from './reload';

reloadAfterUpdate();
initTheme();
const basename = import.meta.env.BASE_URL.replace(/\/$/, '') || '/';
const { element } = createApp(PAGES, (routes) => createBrowserRouter(routes, { basename }));
const root = createRoot(document.getElementById('root')!);
// nothing is drawn before its words are there; without any, index.html says so in both languages (a second later, as
// the page may just be loading again: reload.ts)
void firstLanguage().then(
  () => root.render(<StrictMode>{element}</StrictMode>),
  () => setTimeout(() => document.documentElement.classList.add('failed'), 1000),
);
