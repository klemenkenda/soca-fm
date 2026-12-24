import { screen } from '@testing-library/react';

import { ANONYMOUS, renderApp, stubApi } from '../test/app';

const source = { name: 'cmems', title: 'Marine', domain: 'sea', attribution: 'Copernicus Marine', licence: 'free', access_class: 'public', n_series: 1, n_obs: 1 };
const show = async (more: object) => {
  stubApi({
    'GET /api/v1/auth/me': { body: ANONYMOUS },
    'GET /api/v1/ready': { body: { status: 'ok', database: true, loader_lag_s: 1 } },
    'GET /api/v1/alerts': { body: { items: [], attribution: [] } },
    'GET /api/v1/sources': { body: { items: [{ ...source, ...more }] } },
  });
  await renderApp('/licences');
  await screen.findByText('Copernicus Marine');
};

test('the products of a source are listed with their DOIs', async () => {
  await show({ citations: [{ text: 'Waves (2025).', doi: '10.48670/mds-00376' }, { text: 'Radar', doi: null }] });
  expect(screen.getByRole('link', { name: '10.48670/mds-00376' })).toHaveAttribute('href', 'https://doi.org/10.48670/mds-00376');
  expect(screen.getByText(/no DOI found/)).toBeInTheDocument();
});

test('the original files of a source are open to a visitor', async () => {
  await show({ originals: [{ name: '2025', url: 'https://example.org/2025.xlsx', fetched: '2026-12-24' }] });
  expect(screen.getByText('Original files')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: '2025', hidden: true })).toHaveAttribute('href', 'https://example.org/2025.xlsx');
});

test.each([{}, { citations: null }, { citations: [] }])('without a list nothing stands in its place: %j', async (more) => {
  await show(more);
  expect(screen.queryByRole('group')).toBeNull();
  expect(screen.queryByText(/how to cite/)).toBeNull();
});

test('a credit that names this page says "listed below" here, when there is a list', async () => {
  const attribution = 'Copernicus Marine, each product with its DOI on the page Data and licences';
  const sources = [
    { ...source, attribution, citations: [{ text: 'Waves (2025).', doi: '10.48670/mds-00376' }] },
    { ...source, name: 'other', title: 'Other', attribution: 'Other, see the page Data and licences' },
  ];
  stubApi({
    'GET /api/v1/auth/me': { body: ANONYMOUS },
    'GET /api/v1/ready': { body: { status: 'ok', database: true, loader_lag_s: 1 } },
    'GET /api/v1/alerts': { body: { items: [], attribution: [] } },
    'GET /api/v1/sources': { body: { items: sources } },
  });
  await renderApp('/licences');
  expect(await screen.findByText('Copernicus Marine, each product with its DOI listed below')).toBeInTheDocument();
  expect(screen.getByText('Other, see the page Data and licences')).toBeInTheDocument();
});
