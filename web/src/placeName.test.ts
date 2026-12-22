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
