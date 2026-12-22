import { screen } from '@testing-library/react';

import { formatArea } from '../format';
import { person, renderApp, stubApi } from '../test/app';

const show = async (type: string, register: object) => {
  stubApi({
    'GET /api/v1/auth/me': { body: person('analyst') },
    'GET /api/v1/ready': { body: { status: 'ok', database: true, loader_lag_s: 1 } },
    'GET /api/v1/alerts': { body: { items: [], attribution: [] } },
    'GET /api/v1/quantities': { body: { items: [] } },
    'GET /api/v1/entities/5': {
      body: { entity_id: 5, name: 'Voda', type, geom_quality: 'exact', attrs: { register }, xrefs: [], relations: [], series: [], attribution: [] },
    },
  });
  await renderApp('/entities/5');
  await screen.findByRole('heading', { name: 'Voda' });
};
const fact = (term: string) => screen.queryByText(term, { selector: 'dt' })?.nextElementSibling?.textContent;

test('an area is in the unit one can picture', () => {
  expect(formatArea(3_281_400, 'en')).toBe('3.28 km²');
  expect(formatArea(1_000_000, 'en')).toBe('1 km²');
  expect(formatArea(45_670, 'en')).toBe('4.6 ha');
  expect(formatArea(45_670, 'sl')).toBe('4,6 ha');
  expect(formatArea(999, 'en')).toBe('999 m²');
});

test('a lake says what kind of water it is and how large', async () => {
  await show('water_body', { source: 'drsv_hidro', kind: 'oxbow', area_m2: 45_670 });
  expect(fact('Kind of water')).toBe('oxbow');
  expect(fact('Area')).toBe('4.6 ha, by the state water cadastre');
});

test('a lake is what its type is called, which is not said twice', async () => {
  await show('water_body', { source: 'drsv_hidro', kind: 'lake', area_m2: 3_178_060 });
  expect(fact('Type')).toBe('lake or pond');
  expect(fact('Kind of water')).toBeUndefined();
  expect(fact('Area')).toMatch(/^3\.18 km²/);
});

test('a dry reservoir says that it is empty most of the time', async () => {
  await show('reservoir', { source: 'drsv_hidro', dry: true, area_m2: 120_000 });
  expect(fact('Kind of water')).toMatch(/only in a flood/);
  expect(fact('Area')).toMatch(/^12 ha/);
});

test('the area of a dam or a substation is no water', async () => {
  await show('dam', { source: 'drsv_hidro', area_m2: 5_000 });
  expect(fact('Area')).toBeUndefined();
});
