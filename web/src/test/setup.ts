import '@testing-library/jest-dom/vitest';

import { cleanup, configure } from '@testing-library/react';
import { afterEach } from 'vitest';

import { addWords } from '../i18n';
import en from '../i18n/locales/en.json';
import sl from '../i18n/locales/sl.json';

// a test has both languages from the start, whichever it asks for and whatever ran before it
addWords('sl', sl);
addWords('en', en);

// a test waits for what it looks for; on a busy machine that takes longer than the usual second
configure({ asyncUtilTimeout: 8000 });

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
