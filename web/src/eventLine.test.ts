import i18next from 'i18next';
import { beforeAll, expect, test } from 'vitest';

import { calm, countedAs, fold, lineOf, roadWeather, tell, type EventItem, type Reader } from './eventLine';
import en from './i18n/locales/en.json';
import sl from './i18n/locales/sl.json';

const NOW = Date.parse('2026-12-23T08:30:00Z'); // 09:30 in Ljubljana
const NAMES: Record<string, string> = {
  power_cut: 'Izklop elektrike',
  power_cut_planned: 'Načrtovan izklop elektrike',
  power_cut_unplanned: 'Nenačrtovan izpad elektrike',
  grid_outage_planned: 'Načrtovan izklop',
  earthquake: 'Potres',
  warning_wind: 'Opozorilo za veter',
  roadworks: 'Delo na cesti',
  obstacle: 'Ovira na cesti',
  intervention_fire: 'Požar ali eksplozija',
  traffic_accident: 'Prometna nesreča',
  lightning: 'Strela',
  satellite_hotspot: 'Toplotna točka s satelita',
  satellite_heat_known: 'Znan vir toplote s satelita',
};
let readers: Record<string, Reader>;
beforeAll(async () => {
  const make = async (lang: string) => {
    const own = i18next.createInstance();
    await own.init({ lng: lang, resources: { sl: { translation: sl }, en: { translation: en } }, interpolation: { escapeValue: false } });
    const municipality = (id: number) => (id === 7 ? 'Celje' : undefined);
    return { t: own.t, lang, now: NOW, nameOf: (type: string) => (lang === 'sl' ? (NAMES[type] ?? type) : type), municipality };
  };
  readers = { sl: await make('sl'), en: await make('en') };
});

let id = 0;
const event = (type: string, t_start: string, t_end: string | null, attrs: Record<string, unknown>, more: Partial<EventItem> = {}) =>
  ({ event_id: ++id, type, source: 'x', ext_id: `${id}`, t_start, t_end, attrs, geom_quality: 'unknown', first_seen: t_start, last_seen: t_start, ...more }) as EventItem;
/** no-break and thin spaces of Intl as plain ones */
const say = (e: EventItem, lang = 'sl') => lineOf(tell(e, readers[lang]!)).replace(/[\u00a0\u202f\u2009]/g, ' ');

test('a power cut says where, when, how long, who and why', () => {
  const maribor = { station: 'TP Plač', area: 'Zgornja Kungota', distributor: 'Elektro Maribor', reason: 'Vzdrževalna dela', places: null, town: null, ended_early: false };
  const e = event('power_cut_planned', '2026-12-23T07:00:00Z', '2026-12-23T11:00:00Z', maribor);
  expect(say(e)).toBe('Načrtovan izklop elektrike: Zgornja Kungota, TP Plač · danes 08:00–12:00 (4 h) · Elektro Maribor · razlog po navedbi distributerja: vzdrževalna dela');
  expect(say(e, 'en')).toContain('Zgornja Kungota, TP Plač · today 08:00–12:00 (4');
  const open = event('power_cut_unplanned', '2026-12-23T07:10:00Z', null, { town: 'Tolmin', places: ['VOLČE'], distributor: 'Elektro Primorska' });
  expect(say(open)).toBe('Nenačrtovan izpad elektrike: Tolmin, Volče · od danes 08:10, konec ni znan · Elektro Primorska');
  const kranj = event('power_cut_planned', '2026-12-24T07:00:00Z', '2026-12-24T07:45:00Z', { station: 'LIPA', area: 'Kranj', places: ['KRANJ LIPOVA ULICA'], distributor: 'Elektro Gorenjska' });
  expect(say(kranj)).toBe('Načrtovan izklop elektrike: Kranj Lipova Ulica, TP Lipa · jutri 08:00–08:45 (45 min) · Elektro Gorenjska');
});

test('what the source does not say is left out', () => {
  expect(say(event('power_cut_planned', '2026-12-25T07:00:00Z', '2026-12-25T09:30:00Z', {}))).toBe('Načrtovan izklop elektrike · 25. dec. 08:00–10:30 (2 h 30 min)');
  for (const type of Object.keys(NAMES)) {
    for (const lang of ['sl', 'en']) expect(say(event(type, '2026-12-23T07:00:00Z', null, {}), lang)).not.toMatch(/null|undefined|NaN|eventLine|: ·|· ·|·\s*$/);
  }
});

test('the other kinds say their own things', () => {
  expect(say(event('earthquake', '2026-12-22T22:05:00Z', null, { place: 'LITIJA', depth_km: 7.4, felt: true }, { magnitude: 2.4, source: 'arso_potresi' }))).toBe(
    'Potres M 2,4: Litija · včeraj 23:05 · globina 7 km · čutili so ga · ARSO',
  );
  expect(say(event('warning_wind', '2026-12-23T05:00:00Z', '2026-12-24T05:00:00Z', { area: 'jugozahod' }, { severity: 2, source: 'meteoalarm' }))).toBe(
    'Opozorilo za veter: Jugozahod · danes 06:00 – jutri 06:00 (24 h) · oranžno opozorilo · ARSO',
  );
  expect(say(event('grid_outage_planned', '2026-12-20T07:00:00Z', '2027-01-20T07:00:00Z', { name: 'TEŠ 6' }, { magnitude: 540, source: 'entsoe' }))).toBe(
    'Načrtovan izklop: TEŠ 6 · 20. dec. – 20. jan. 2027 (31 dni) · ni na voljo do 540 MW · ENTSO-E',
  );
  expect(say(event('intervention_fire', '2026-12-23T07:00:00Z', null, { municipality: 'Celje', subtype_name: 'Požar v naravi', live: true }))).toBe(
    'Požar ali eksplozija: Celje · danes 08:00 · Požar v naravi',
  );
  // the report fills up over a week: only then is it said that an incident is not in it
  expect(say(event('intervention_fire', '2026-12-10T07:00:00Z', null, { municipality: 'Celje', live: true }))).toBe('Požar ali eksplozija: Celje · 10. dec. 08:00 · ni v letnem poročilu');
  const road = { road: 'H4, Nova Gorica - Razdrto', text_sl: 'Vozilo v SOS niši.', open: true };
  expect(say(event('obstacle', '2026-12-23T07:00:00Z', null, road, { entity_id: 7, severity: 2 }))).toBe(
    'Ovira na cesti: H4, Nova Gorica - Razdrto, Celje · od danes 08:00, konec ni znan · srednji vpliv na promet · Vozilo v SOS niši',
  );
  // the planned end is past, yet the operator still lists it: that end is not repeated
  expect(say(event('roadworks', '2026-11-03T07:00:00Z', '2026-12-20T07:00:00Z', { road: 'A1', open: true }))).toBe('Delo na cesti: A1 · od 3. nov. 08:00, konec ni znan');
});

test('capitals of a source are calmed, short words stay', () => {
  expect(calm('KRANJ SAVSKA LOKA')).toBe('Kranj Savska Loka');
  expect(calm('RTP')).toBe('RTP');
  expect(calm('LESCE PRI ŽEL. POSTAJI')).toBe('Lesce pri Žel. Postaji');
  expect(calm('ZGORNJE JEZERSKO ZGORNJE JEZERSKO')).toBe('Zgornje Jezersko');
  expect(calm('T-361 POLICE 3-HUDRGA')).toBe('T-361 Police 3-Hudrga');
  expect(calm('Zgornja Kungota')).toBe('Zgornja Kungota');
});

test('many cuts of one distributor on one day fold; areas of one warning share a line; the order stays', () => {
  const cut = (who: string, day: string) => event('power_cut_planned', `2026-12-${day}T07:00:00Z`, `2026-12-${day}T09:00:00Z`, { distributor: who });
  const wind = (area: string) => event('warning_wind', '2026-12-24T05:00:00Z', '2026-12-25T05:00:00Z', { area }, { severity: 1 });
  const list = [cut('A', '24'), wind('jugozahod'), cut('A', '24'), cut('B', '24'), wind('severovzhod'), cut('A', '24'), cut('A', '25')];
  const got = fold(list, readers.sl!);
  expect(got.map((f) => [f.events.length, f.folded, f.places.length])).toEqual([[3, true, 0], [2, false, 2], [1, false, 0], [1, false, 0]]);
  expect(got.flatMap((f) => f.events)).toHaveLength(list.length);
});

test('an unplanned cut that lies ahead is just a cut until it begins', () => {
  const bovec = { town: 'Bovec', places: ['PLUŽNA'], distributor: 'Elektro Primorska' };
  const ahead = event('power_cut_unplanned', '2026-12-23T09:00:00Z', '2026-12-23T13:00:00Z', bovec);
  const begun = event('power_cut_unplanned', '2026-12-23T08:15:00Z', '2026-12-23T13:00:00Z', bovec);
  expect(say(ahead)).toMatch(/^Izklop elektrike: Bovec, Plužna · danes 10:00–14:00/);
  expect(say(begun)).toMatch(/^Nenačrtovan izpad elektrike: Bovec, Plužna · danes 09:15–14:00/);
  const counted = (e: EventItem, count: number) => readers.sl!.t(`eventLine.${countedAs(e, NOW)}`, { count });
  expect(counted(ahead, 3)).toBe('3 izklopi elektrike');
  expect(counted(begun, 3)).toBe('3 nenačrtovani izpadi elektrike');
  expect(counted(event('power_cut_planned', '2026-12-24T08:00:00Z', null, {}), 13)).toBe('13 načrtovanih izklopov elektrike');
});

test('fog on the road is called fog, and only what the operator calls so', () => {
  const on = (text_sl: string, text_en = '') => event('weather_condition', '2026-12-23T04:00:00Z', null, { road: 'A9, Vzorec - Primer', text_sl, text_en, open: true });
  expect(say(on('megla, zmanjšana vidljivost, megla v pasovih'))).toBe(
    'Megla, zmanjšana vidljivost: A9, Vzorec - Primer · od danes 05:00, konec ni znan · megla v pasovih',
  );
  expect(roadWeather(on('', 'fog, reduced visibility'))).toBe('fog');
  expect(roadWeather(on('dim, zmanjšana vidljivost'))).toBeNull();
  expect(roadWeather(on('zimske razmere, popolna zapora', 'snow condition, road closed'))).toBe('snow');
  expect(roadWeather(on('poledica'))).toBe('ice');
  expect(roadWeather(on('močan veter'))).toBe('wind');
  expect(roadWeather(on('voda na cestišču'))).toBe('water');
  expect(say(on('dim, zmanjšana vidljivost'))).toMatch(/^weather_condition: /);
});

test('a short list: announced cuts are one line, an outage that nobody planned has its own', () => {
  const cut = (type: string, start: string) => event(type, start, '2026-12-23T23:00:00Z', { distributor: 'Elektro Maribor' });
  const [begun, again] = [cut('power_cut_unplanned', '2026-12-23T01:00:00Z'), cut('power_cut_unplanned', '2026-12-23T02:00:00Z')];
  const two = [cut('power_cut_planned', '2026-12-23T03:00:00Z'), cut('power_cut_planned', '2026-12-23T04:00:00Z')];
  const third = cut('power_cut_unplanned', '2026-12-23T02:30:00Z');
  expect(fold([begun, again, third, ...two], readers.sl!, true).map((f) => f.events.length)).toEqual([1, 1, 1, 2]);
  expect(fold([begun, again, third, ...two], readers.sl!).map((f) => f.events.length)).toEqual([3, 1, 1]);
});

test('a hot spot is never told as a fire, and a known source of heat says what it is', () => {
  const seen = { satellite: 'NOAA-20', confidence: 'nominal' };
  const plain = event('satellite_hotspot', '2026-12-23T00:30:00Z', null, seen, { entity_id: 7, source: 'firms' });
  expect(say(plain)).toBe('Toplotna točka s satelita: Celje · danes 01:30 · ni poročilo o požaru · NOAA-20 · NASA FIRMS');
  const works = { ...seen, heat: 'cement_works', place: 'cementarna v Anhovem', place_en: 'the cement works at Anhovo' };
  const known = event('satellite_heat_known', '2026-12-23T00:30:00Z', null, works, { entity_id: 7, source: 'firms' });
  expect(say(known)).toBe('Znan vir toplote s satelita: cementarna v Anhovem · danes 01:30 · stalen vir toplote; pravi požar na istem mestu bi bil videti enako · NOAA-20 · NASA FIRMS');
  expect(say(known, 'en')).toContain('the cement works at Anhovo');
  const roof = event('satellite_heat_known', '2026-07-23T11:30:00Z', null, { ...seen, confidence: 'low', heat: 'reflection', place: 'Nazarje' }, { source: 'firms' });
  expect(say(roof)).toContain('verjetno odsev sonca s strehe; pravi požar na istem mestu bi bil videti enako · nezanesljivo zaznana');
});
