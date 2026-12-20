// Slovenian first, English beside it. Every text a person reads is in locales/*.json.
import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';

import { setApiLanguage } from '../api/client';
import en from './locales/en.json';
import sl from './locales/sl.json';

export const LANGUAGES = ['sl', 'en'] as const;
export type Language = (typeof LANGUAGES)[number];
/** How each language calls itself; not translated. */
export const LANGUAGE_NAMES: Record<Language, string> = { sl: 'Slovensko', en: 'English' };

const KEY = 'soca-dt.lang';

function stored(): Language {
  try {
    const value = window.localStorage.getItem(KEY);
    if (value === 'sl' || value === 'en') return value;
  } catch {
    // no storage (a private window): the browser's language
  }
  return navigator.language?.toLowerCase().startsWith('en') ? 'en' : 'sl';
}

function apply(lang: string): void {
  document.documentElement.lang = lang;
  setApiLanguage(lang);
}

void i18n.use(initReactI18next).init({
  resources: { sl: { translation: sl }, en: { translation: en } },
  lng: stored(),
  fallbackLng: 'en',
  interpolation: { escapeValue: false }, // React writes every string as text
});
apply(i18n.language);

i18n.on('languageChanged', (lang) => {
  apply(lang);
  try {
    window.localStorage.setItem(KEY, lang);
  } catch {
    // not kept; the choice lasts for this visit
  }
});

export default i18n;
