import { screen } from '@testing-library/react';

import { renderApp, stubApi } from '../test/app';

const source = { name: 'cmems', title: 'Marine', domain: 'sea', attribution: 'Copernicus Marine', licence: 'free', access_class: 'public', n_series: 1, n_obs: 1 };
const show = async (more: object) => {
  stubApi({
    'GET /api/v1/auth/me': { status: 401, body: {} },
    'GET /api/v1/ready': { body: { status: 'ok', database: true, loader_lag_s: 1 } },
    'GET /api/v1/alerts': { body: { items: [], attribution: [] } },
    'GET /api/v1/sources': { body: { items: [{ ...source, ...more }] } },
  });
  await renderApp('/licences');
  await screen.findByText('Copernicus Marine', {}, { timeout: 8000 }); // the page is loaded on demand
};

test('the products of a source are listed with their DOIs', async () => {
  await show({ citations: [{ text: 'Waves (2025).', doi: '10.48670/mds-00376' }, { text: 'Radar', doi: null }] });
  expect(screen.getByRole('link', { name: '10.48670/mds-00376' })).toHaveAttribute('href', 'https://doi.org/10.48670/mds-00376');
  expect(screen.getByText(/no DOI found/)).toBeInTheDocument();
});

test.each([{}, { citations: null }, { citations: [] }])('without a list nothing stands in its place: %j', async (more) => {
  await show(more);
  expect(screen.queryByRole('group')).toBeNull();
  expect(screen.queryByText(/how to cite/)).toBeNull();
});
