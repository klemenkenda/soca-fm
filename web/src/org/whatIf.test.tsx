// "What if" of a portal: what stands in the zones, and that a place without a map never looks safe. Numbers are invented.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';

import i18n from '../i18n';
import { stubApi } from '../test/app';
import { OrgContext, type Org } from './context';
import { OrgWhatIf } from './WhatIf';

const area = (entity_id: number, name: string) => ({ entity_id, name, geometry: { type: 'Polygon', coordinates: [] } });
const ORG: Org = { slug: 'example', name: 'Example', emblem: null, municipality: area(9, 'Example'), neighbours: [area(8, 'Beside'), area(7, 'Unmapped')], ids: [9, 8, 7], box: [14, 46, 14.2, 46.2], around: [14, 46, 14.4, 46.2], modules: ['scenarios'], dashboards: [], boards: ['floods'] };
const town = (municipality_id: number, n: number, n_all: number) => ({ municipality_id, municipality: 'x', n, n_all });
const HERE = [
  { subject: 'building', category: 'residential', n: 40, n_all: 800, people: 123 },
  { subject: 'building', category: 'garage', n: 10, n_all: 200, people: 0 },
  { subject: 'entity', category: 'fire_station', n: 1, n_all: 4 },
  { subject: 'entity', category: 'water_source', n: 3, n_all: 5 },
];

/** `mapped`: how many of the 1,000 buildings of the municipality the hazard's map has. */
const show = (org: Org, mapped: number) => {
  stubApi({
    'GET /api/v1/exposure': {
      body: (request: Request) => {
        const asked = new URL(request.url).searchParams;
        const cover = [town(9, mapped, 1000), town(8, 500, 500), town(7, 0, 300)];
        const towns = [town(9, 50, 1000), town(8, 50, 500), town(7, 0, 300)];
        return { items: asked.get('scenario') === 'valid' ? cover : asked.get('by') === 'category' ? HERE : towns, attribution: [] };
      },
    },
  });
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <OrgContext value={org}>
          <OrgWhatIf />
        </OrgContext>
      </MemoryRouter>
    </QueryClientProvider>,
  );
};
beforeEach(() => i18n.changeLanguage('en'));

test('counts what stands in the zones, without the water supply', async () => {
  show(ORG, 1000);
  const here = await screen.findByRole('region', { name: 'Example' });
  expect(await within(here).findByText('50')).toBeInTheDocument();
  expect(within(here).getByText('120')).toBeInTheDocument();
  expect(within(here).getAllByRole('listitem')).toHaveLength(3);
  const beside = screen.getByRole('region', { name: 'Beside the neighbours' });
  expect((await within(beside).findAllByRole('listitem')).map((x) => x.textContent)).toEqual(['Example5 %', 'Beside10 %', 'Unmappednot mapped']);
});

test('a municipality that the map does not have is not shown as safe', async () => {
  show(ORG, 0);
  await userEvent.click(screen.getByRole('button', { name: 'Landslides' }));
  const here = await screen.findByRole('region', { name: 'Example' });
  expect(await within(here).findByText(/does not mean it is safe/)).toBeInTheDocument();
  expect(within(here).queryByText('50')).toBeNull();
});

test('opens with the hazard whose map has the most of the place', async () => {
  const { unmount } = show(ORG, 1000);
  expect(await screen.findByRole('button', { name: 'Landslides', pressed: true })).toBeInTheDocument();
  unmount();
  show(ORG, 500);
  expect(await screen.findByRole('button', { name: 'Wildfire', pressed: true })).toBeInTheDocument();
});

test('a map that has hardly any of the buildings gives no numbers', async () => {
  show(ORG, 13);
  await userEvent.click(screen.getByRole('button', { name: 'Landslides' }));
  const here = await screen.findByRole('region', { name: 'Example' });
  expect(await within(here).findByText(/has only 1.3 % of the buildings here/)).toBeInTheDocument();
  expect(within(here).queryByText('50')).toBeNull();
  const beside = screen.getByRole('region', { name: 'Beside the neighbours' });
  expect((await within(beside).findAllByRole('listitem')).map((x) => x.textContent)).toEqual(['Examplehardly mapped', 'Beside10 %', 'Unmappednot mapped']);
});

test('floods stand with the rivers, or here where there is no such dashboard', async () => {
  const { unmount } = show(ORG, 1000);
  expect(screen.getByRole('link', { name: 'To the rivers and floods' })).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Floods' })).toBeNull();
  unmount();
  show({ ...ORG, boards: [] }, 1000);
  await userEvent.click(screen.getByRole('button', { name: 'Floods' }));
  expect(screen.getByRole('button', { name: '100-year flood' })).toHaveAttribute('aria-pressed', 'true');
  expect(screen.getByRole('region', { name: 'What is not here' })).toHaveTextContent('power outage');
});
