import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { expect, test, vi } from 'vitest';

import i18n from '../../i18n';
import { refusal } from '../../test/limits';
import { EventPhases } from './EventPhases';

const HOUR = 3_600_000;
const at = (h: number) => new Date(Date.now() + h * HOUR).toISOString();
let id = 0;
const cut = (station: string, from: number, to: number, distributor = 'Elektro Maribor') => ({
  event_id: ++id, type: 'power_cut_planned', source: 'power_cuts', ext_id: `${id}`, t_start: at(from), t_end: at(to), lon: null, lat: null,
  geom_quality: 'unknown', entity_id: null, severity: null, magnitude: null, first_seen: at(-30), last_seen: at(0), attrs: { station, distributor },
}); // prettier-ignore

/** Answers by phase; a list of lists is several pages. */
function events(pages: Record<string, object[][]>, sources = ['sos112', 'nap', 'power_cuts'], anonymous = false) {
  const asked: URLSearchParams[] = [];
  vi.stubGlobal('fetch', async (request: Request) => {
    const not = refusal(request.method, request.url);
    if (not) throw new Error(not);
    const url = new URL(request.url);
    const q = url.searchParams;
    let body: object = { items: [], municipalities: [], attribution: [] };
    if (url.pathname.endsWith('/events')) {
      asked.push(q);
      const [n, all] = [Number(q.get('cursor') ?? 0), pages[q.get('phase')!] ?? [[]]];
      body = { items: all[n], next: n + 1 < all.length ? `${n + 1}` : null, attribution: [] };
    }
    if (url.pathname.endsWith('/sources')) body = { items: sources.map((name) => ({ name })) };
    if (url.pathname.endsWith('/auth/me')) body = { anonymous };
    if (url.pathname.endsWith('/events/types')) {
      body = { items: [{ code: 'power_cut', parent: null, name: 'Izklop' }, { code: 'power_cut_planned', parent: 'power_cut', name: 'Načrtovan izklop elektrike' }] };
    }
    return new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } });
  });
  return asked;
}

async function show(rows = { now: 5, coming: 5, over: 5 }) {
  await i18n.changeLanguage('sl');
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<MemoryRouter><QueryClientProvider client={client}><EventPhases rows={rows} filter={{ start: at(-24) }} /></QueryClientProvider></MemoryRouter>);
  await screen.findAllByRole('listitem').catch(() => undefined);
}
const part = (name: string) => within(screen.getByRole('heading', { name }).closest('section')!);

test('what goes on stands first, then what comes, then what is over', async () => {
  const asked = events({ now: [[cut('TP Plač', -1, 3)]], coming: [[cut('TP Jutri', 24, 28), cut('TP Teden', 170, 172)]] });
  await show();
  expect(screen.getAllByRole('heading').map((h) => h.textContent)).toEqual(['Zdaj', 'Prihaja', 'Minilo']);
  const now = part('Zdaj').getByRole('listitem');
  expect(now).toHaveTextContent('Načrtovan izklop elektrike: TP Plač');
  expect(now).toHaveTextContent('Elektro Maribor');
  expect(part('Prihaja').getAllByRole('listitem').map((x) => /TP (Jutri|Teden)/.exec(x.textContent)![0])).toEqual(['TP Jutri', 'TP Teden']);
  expect(await part('Minilo').findByText('V tem času ni minilo nič.')).toBeInTheDocument();
  expect(screen.queryByText(/vidijo prijavljeni/)).not.toBeInTheDocument();
  // only what is over is asked for since a time: a thing that goes on may have begun long before
  expect(asked.map((q) => [q.get('phase'), q.has('start')]).sort()).toEqual([['coming', false], ['now', false], ['over', true]]);
});

test('many cuts of one distributor on a day are one line that opens, and the far future is behind a button', async () => {
  const day = 48;
  const many = ['A', 'B', 'C'].map((s) => cut(`TP ${s}`, day, day + 0.5));
  events({ coming: [[...many, cut('TP Drugje', day + 1, day + 2, 'Elektro Primorska')], [cut('TP Daleč', 400, 402)]] });
  await show({ now: 1, coming: 1, over: 1 });
  const coming = part('Prihaja');
  expect(coming.getByText(/^3 načrtovani izklopi elektrike, Elektro Maribor, /)).toBeInTheDocument();
  expect(coming.getByText('TP B')).toBeInTheDocument();
  expect(coming.getByText(/^3 načrtovani izklopi/).closest('summary')).toHaveTextContent(/\d\d:\d\d.*\d\d:\d\d/); // a fold says when, too
  expect(coming.queryByText(/TP Drugje/)).not.toBeInTheDocument();
  await userEvent.click(coming.getByRole('button', { name: 'Pokaži več' }));
  expect(await coming.findByText(/TP Drugje/)).toBeInTheDocument();
  expect(await coming.findByText(/TP Daleč/)).toBeInTheDocument();
  expect(coming.queryByRole('button', { name: 'Pokaži več' })).not.toBeInTheDocument();
});

test('who may not see everything reads that the list is empty only as far as they may see, and nothing of what is hidden', async () => {
  events({}, ['arso_live'], true);
  await show();
  expect(await screen.findByText('Med javnimi podatki zdaj ne traja nič.')).toBeInTheDocument();
  expect(screen.getByText(/^Intervencije, dogodke na cestah in izklope elektrike vidijo prijavljeni z dostopom\./)).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Prijavite se' })).toHaveAttribute('href', '/login?next=%2F');
  expect(document.body.textContent).not.toMatch(/Zdaj ne traja|Elektro|\d/);
});

test('somebody logged in who lacks one of the closed sources is told the same, without a way to log in', async () => {
  events({}, ['sos112', 'nap']);
  await show();
  expect(await screen.findByText('Med podatki, ki jih vidite, zdaj ne traja nič.')).toBeInTheDocument();
  expect(screen.getByText(/vidijo prijavljeni z dostopom/)).toBeInTheDocument();
  expect(screen.queryByRole('link')).not.toBeInTheDocument();
});
