import i18n from './i18n';
import { placeName } from './placeName';

test('what the import calls a water without a name is said in the language of the page', async () => {
  const sl = i18n.getFixedT('sl');
  expect(placeName('Unnamed lake', sl)).toBe('Jezero brez imena');
  expect(placeName('Unnamed reservoir', sl)).toBe('Zadrževalnik brez imena');
  expect(placeName('Dam of Šmartinsko jezero', sl)).toBe('Pregrada: Šmartinsko jezero');
  expect(placeName('Bohinjsko jezero', sl)).toBe('Bohinjsko jezero');
  const en = i18n.getFixedT('en');
  for (const name of ['Unnamed lake', 'Unnamed oxbow', 'Unnamed flooded pit', 'Unnamed reservoir', 'Earth dam', 'Dam of Ribnik'])
    expect(placeName(name, en)).toBe(name);
});

test('a sensor of a citizen has no number, and says in the language of the page what it is', () => {
  const [sl, en] = [i18n.getFixedT('sl'), i18n.getFixedT('en')];
  expect(placeName('Example – Hill (citizen sensor 123)', sl)).toBe('Example – Hill (zasebni senzor)');
  expect(placeName('near Example (citizen sensor 123)', sl)).toBe('Example, okolica (zasebni senzor)');
  expect(placeName('Example – Hill (citizen sensor 123)', en)).toBe('Example – Hill (citizen sensor)');
});

test('a country is said in the language of the page', () => {
  const sl = i18n.getFixedT('sl');
  const en = i18n.getFixedT('en');
  expect(placeName('Hungary', sl)).toBe('Madžarska');
  expect(placeName('Italy North', sl)).toBe('Severna Italija');
  for (const name of ['Austria', 'Croatia', 'European Union', 'Hungary', 'Italy', 'Italy North', 'Slovenia']) {
    expect(placeName(name, en)).toBe(name);
    expect(placeName(name, sl)).not.toBe(name);
  }
});

test('a road section of which only a number is known is described in the language of the page', () => {
  const sl = i18n.getFixedT('sl');
  const en = i18n.getFixedT('en');
  const made: [string, string][] = [
    ['Local road', 'Lokalna cesta'],
    ['Motorway', 'Avtocesta'],
    ['A1', 'A1'],
    ['H3', 'H3'],
    ['Slip road', 'Priključek'],
    ['Slip road of A1', 'Priključek na A1'],
    ['Main road G2-106', 'Glavna cesta G2-106'],
    ['Regional road R1-201', 'Regionalna cesta R1-201'],
    ['Regional road RT-901', 'Regionalna cesta RT-901'],
  ];
  for (const [name, said] of made) {
    expect(placeName(name, sl)).toBe(said);
    expect(placeName(`${name} near Novo mesto`, sl)).toBe(`${said}, Novo mesto`);
    expect(placeName(`${name} near Novo mesto`, en)).toBe(`${name} near Novo mesto`);
  }
  expect(placeName('Cesta', en)).toBe('Cesta'); // four villages are called so
  for (const name of ['Selo - Zapuže', 'LC - 130122', 'Main road', 'A1-Vič']) expect(placeName(name, sl)).toBe(name);
});

test('a patch of land seen from space is described in the language of the page', () => {
  const sl = i18n.getFixedT('sl');
  const en = i18n.getFixedT('en');
  expect(placeName('Forest mixed, Kras', sl)).toBe('Mešani gozd, Kras');
  expect(placeName('Cerkniško jezero, lake floor', sl)).toBe('Cerkniško jezero, dno');
  for (const name of ['Forest mixed, Kras', 'Built up, Hrušica in Nanos', 'Cerkniško jezero, north', 'Sea, Gulf of Koper']) expect(placeName(name, en)).toBe(name);
  for (const name of ['Water', 'Selo, Kras']) expect(placeName(name, sl)).toBe(name); // not described so
});
