// The whole application in a test: a router in memory and an API that answers from a table.
import { act, render, screen } from '@testing-library/react';
import { createMemoryRouter } from 'react-router';

import { createApp } from '../app';
import i18n from '../i18n';
import { PAGES, type Page } from '../pages';
import { refusal } from './limits';

type Answer = { status?: number; body: unknown };
export const ANONYMOUS = { anonymous: true, via: 'anonymous', scopes: [], sees_everything: false };
export const person = (role: string, more: object = {}) => ({
  anonymous: false, user_id: 1, login: 'ana.novak', role, via: 'session', scopes: ['read'], sees_everything: false, ...more,
});

/** Answers by "METHOD path"; a request nobody expected fails the test with its name, and one that the real API
 * refuses gets its 422. A body may be a function of the request. */
export function stubApi(answers: Record<string, Answer>) {
  const calls: Request[] = [];
  vi.stubGlobal('fetch', async (request: Request) => {
    calls.push(request);
    const { pathname, searchParams } = new URL(request.url);
    const key = `${request.method} ${pathname}`;
    // the lists of events by phase may have answers of their own: "GET /api/v1/events?phase=now"
    const answer = answers[`${key}?phase=${searchParams.get('phase')}`] ?? answers[key];
    if (!answer) throw new Error(`unexpected request: ${key}`);
    const not = refusal(request.method, request.url);
    if (not) return new Response(JSON.stringify({ title: not, status: 422 }), { status: 422, headers: { 'Content-Type': 'application/json' } });
    const body: unknown = typeof answer.body === 'function' ? (answer.body as (r: Request) => unknown)(request) : answer.body;
    return new Response(JSON.stringify(body), {
      status: answer.status ?? 200,
      headers: { 'Content-Type': 'application/json' },
    });
  });
  return calls;
}

let looked = false;

export async function renderApp(at = '/', pages: Page[] = PAGES, lang = 'en') {
  await i18n.changeLanguage(lang);
  const app = createApp(pages, (routes) => createMemoryRouter(routes, { initialEntries: [at] }));
  const view = render(app.element);
  // `findBy…` gives a page one second, and that second is for the page. Two slow things of the test itself would use it
  // up on a busy computer: loading the code of a page that is fetched when it is opened, and the first look for a role
  // in a file, which alone can take longer than a second.
  await act(() => vi.dynamicImportSettled());
  if (!looked) screen.queryByRole('link', { name: 'warm up' });
  looked = true;
  return { ...app, ...view };
}
