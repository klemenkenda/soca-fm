// What stands on the map of the municipality: every measuring place with its value now, what happens and the power cuts.
import type { TFunction } from 'i18next';
import { useMemo, type CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';

import type { Alert, EventItem } from '../../api/queries';
import { eventColour, quakeColour, quantityColour } from '../../colours';
import { AlertIcon } from '../../components/alerts/AlertIcon';
import { measuredIn } from '../../components/alerts/kinds';
import { GLYPHS, kindOf as kindOfEvent } from '../../components/board/marks';
import type { Cut } from '../../components/cuts/cuts';
import { useReader } from '../../components/events/EventPhases';
import { Link } from '../../components/Link';
import { ROAD_GLYPHS } from '../../components/roadWeather/glyphs';
import { lineOf, roadWeather, tell } from '../../eventLine';
import { ageSeconds, formatAge, formatNumber, formatTime, formatUnit } from '../../format';
import { useNow } from '../../hooks';
import { groupOfImportant } from '../../important';
import { placeName } from '../../placeName';
import type { OrgStation } from '../api';
import { eventPath } from '../eventPath';
import css from './area.module.css';
import type { Item } from './AreaMap';
import { cornersOf, OLD_S, waterColour, type Kind, type Place, type Value, type Water, type Way } from './data';

const BOLT = 'M13 2 5 13.500h5.500L9.500 22 19 9.500h-6z';
/** Of what a place sends, what its card says, in this order. */
const SAID: Record<Kind, string[]> = {
  gauge: ['discharge', 'water_level', 'water_temperature'],
  water: ['water_temperature', 'water_oxygen'],
  air: ['pm10', 'pm2_5', 'noise_level'],
  weather: ['air_temperature', 'wind_speed', 'precipitation'],
  road: ['traffic_flow', 'vehicle_speed'],
  ground: ['groundwater_level_rel_surface'],
  other: [],
};
const MOST: Record<Kind, number> = { gauge: 3, water: 2, air: 1, weather: 2, road: 2, ground: 1, other: 0 };
/** How many of the municipality's other places the side of the board tells; on the map only the water has words. */
const BESIDES: [Kind, number][] = [['weather', 1], ['air', 2], ['road', 1]];
/** Gauges beside the municipality with words, and signs of what happened with them; the others say it to the pointer. */
const GAUGES_BESIDE = 3;
const EVENTS_SAID = 3;
const GUSTS_SAID = 3;
/** Open alerts for gusts, the municipality's own first. */
type Gusts = { item: Alert }[];
const stationsOf = (gusts: Gusts) => new Set(gusts.map((g) => g.item.entity_id));
/** What began longer ago than this is a sign without words. */
const JUST_MS = 6 * 3_600_000;
/** Marks of one kind, but for the water: a city has dozens of traffic counters. */
const FEW = 12;
/** Of the neighbours only this is shown: their bicycles, roads and wells would hide the municipality itself. */
const BESIDE = new Set<Kind>(['gauge', 'water', 'weather', 'air']);
const ORDER: Kind[] = ['gauge', 'water', 'weather', 'air', 'road', 'ground', 'other'];
const WHOLE = new Set(['water_level', 'pm10', 'pm2_5', 'traffic_flow', 'vehicle_speed', 'noise_level', 'groundwater_level_rel_surface', 'relative_humidity']);
const ARROW: Record<Way, string> = { up: '↗', down: '↘', still: '→' };
/** An older value says how old it is. */
const TELL_S = 2 * 3600;

export const say = (v: Pick<Value, 'quantity' | 'value' | 'unit'>, lang: string): string =>
  `${formatNumber(v.value, lang, WHOLE.has(v.quantity) ? 0 : Math.abs(v.value) < 10 && v.quantity === 'discharge' ? 2 : 1)} ${formatUnit(v.unit)}`.trim();

export function Trend({ way }: { way: Way | null | undefined }) {
  const { t } = useTranslation();
  if (!way) return null;
  return (
    <span className={css.trend} data-way={way} role="img" aria-label={t(`org.area.way.${way}`)} title={t(`org.area.way.${way}`)}>
      {ARROW[way]}
    </span>
  );
}

export const toneOfPlace = (p: Place, water: Water | undefined): string =>
  p.silent ? 'var(--dim)' : p.kind === 'gauge' ? waterColour(water) : quantityColour(SAID[p.kind].find((q) => p.values.some((v) => v.quantity === q)) ?? p.values[0]?.quantity);

/** As `say`, with a unit where the code of the unit has no sign of its own. */
const sayOf = (v: Value, t: TFunction, lang: string) => (v.quantity === 'traffic_flow' ? t('org.area.vehicles', { n: formatNumber(v.value, lang, 0) }) : say(v, lang));

/** Its newest values that are still of now, in the order in which they are said. */
const freshOf = (p: Place, now: number): Value[] =>
  SAID[p.kind].flatMap((q) => p.values.find((v) => v.quantity === q && ageSeconds(v.ts, now) <= OLD_S) ?? []).slice(0, MOST[p.kind]);

const flowOf = (p: Place) => p.values.find((v) => v.quantity === 'traffic_flow')?.value ?? 0;

/** The gauges of the neighbours that have words: those with high water first, then those above the municipality by how much water they bring. */
export function besideSaid(places: Place[], waters: Map<number, Water>): Set<number> {
  const passed = (p: Place) => waters.get(p.id)?.passed ?? 0;
  const brings = (p: Place) => p.values.find((v) => v.quantity === 'discharge')?.value ?? 0;
  const some = places.filter((p) => p.kind === 'gauge' && !p.own && !p.silent && (p.above !== null || passed(p) > 0));
  return new Set(some.sort((a, b) => passed(b) - passed(a) || brings(b) - brings(a)).slice(0, GAUGES_BESIDE).map((p) => p.id));
}

/** Air, weather and roads of the municipality itself, as a list beside the map. */
export function Besides({ places, stations, own, gusts }: { places: Place[]; stations: OrgStation[]; own: number; gusts: Gusts }) {
  const { t, i18n } = useTranslation();
  const now = useNow();
  const lang = i18n.language;
  // the weather is told of the station with the gust, and one place less of the air, for the gusts need the room
  const gusty = stationsOf(gusts);
  const first = (p: Place) => Number(gusty.has(p.id));
  const rows = BESIDES.flatMap(([kind, most]) =>
    places
      .filter((p) => p.own && p.kind === kind && freshOf(p, now).length > 0)
      .sort((a, b) => first(b) - first(a) || flowOf(b) - flowOf(a))
      .slice(0, gusts.length > 0 ? 1 : most),
  );
  const { bikes, spaces, diesel } = cornersOf(stations, own);
  const price = (v: number) => formatNumber(v, lang, 2);
  const corners = [
    bikes !== null && t('org.board.bikes', { n: formatNumber(bikes, lang) }),
    spaces !== null && t('org.board.spaces', { n: formatNumber(spaces, lang) }),
    diesel && t('org.board.diesel', { price: [...new Set(diesel.map(price))].join('–') }),
  ].filter((x) => x);
  if (rows.length + corners.length === 0) return null;
  return (
    <section className={css.part} aria-label={t('org.board.here')}>
      <h2>{t('org.board.here')}</h2>
      <ul className={css.rows}>
        {rows.map((p) => (
          <li key={p.id}>
            <span className={css.named}>
              <span className={css.dot} style={{ '--tone': toneOfPlace(p, undefined) } as CSSProperties} />
              <Link to={`/entities/${p.id}`}>{placeName(p.name, t)}</Link>
            </span>
            <span>
              {freshOf(p, now).map((v, i) => (
                <span key={v.series_id}>
                  {i > 0 && ' · '}
                  {p.kind === 'air' && <small>{t(`org.area.quantity.${v.quantity}`)} </small>}
                  <b>{sayOf(v, t, lang)}</b>
                </span>
              ))}
            </span>
          </li>
        ))}
        {corners.length > 0 && (
          <li>
            <small>
              {corners.map((c, i) => (
                <span key={i}>
                  {i > 0 && ' · '}
                  <span className={css.corners}>{c}</span>
                </span>
              ))}
            </small>
          </li>
        )}
      </ul>
    </section>
  );
}

function PlaceCard({ place, water }: { place: Place; water: Water | undefined }) {
  const { t, i18n } = useTranslation();
  const now = useNow();
  const lang = i18n.language;
  const values = SAID[place.kind].flatMap((q) => place.values.find((v) => v.quantity === q) ?? []).slice(0, MOST[place.kind]);
  const [first, ...rest] = values;
  const age = first ? ageSeconds(first.ts, now) : 0;
  const name = placeName(place.name, t);
  return (
    <Link className={css.value} to={`/entities/${place.id}`} data-silent={place.silent || undefined} style={{ '--tone': toneOfPlace(place, water) } as CSSProperties}>
      <b>{place.above ? t('org.area.from', { name }) : name}</b>
      {first ? (
        <>
          <span>
            <strong>{sayOf(first, t, lang)}</strong> <Trend way={water?.way} />
          </span>
          {rest.map((v) => (
            <span key={v.series_id}>{sayOf(v, t, lang)}</span>
          ))}
          {place.above?.hours && <small>{t('org.area.usually', { n: formatNumber(place.above.hours.median, lang, 1), to: placeName(place.above.to_gauge.name, t) })}</small>}
          {place.file ? <small>{t('orgLocal.fromFile', { time: formatTime(first.ts, lang) })}</small> : age > TELL_S && <small>{formatAge(age, lang)}</small>}
        </>
      ) : (
        <span>{t('org.area.silent')}</span>
      )}
    </Link>
  );
}

const Glyph = ({ d, colour }: { d: string; colour: string }) => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <circle cx="12" cy="12" r="11.500" fill={colour} stroke="var(--panel-solid)" strokeWidth="1" />
    <path transform="translate(4.500 4.500) scale(.625)" d={d} fill="none" stroke="#fff" strokeWidth="2.400" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

/** What an event is drawn with; the same as in the lists and on the board of the country. */
export function signOf(e: EventItem): { d: string; colour: string } {
  if (e.type.startsWith('power_cut')) return { d: BOLT, colour: eventColour('power_cut') };
  const kind = kindOfEvent(e);
  const d = kind ? GLYPHS[kind] : ROAD_GLYPHS[roadWeather(e) ?? 'other'];
  return { d, colour: e.type === 'earthquake' ? quakeColour(e.magnitude) : eventColour(groupOfImportant(e.type) ?? e.type) };
}
export const Sign = ({ e }: { e: EventItem }) => <Glyph {...signOf(e)} />;

/** Those at one place together: an incident of which only the municipality is known stands in the middle of it. */
export function atOnePlace<T extends { lon: number; lat: number }>(list: T[]): T[][] {
  const by = new Map<string, T[]>();
  for (const x of list) {
    const key = `${x.lon.toFixed(3)}/${x.lat.toFixed(3)}`;
    by.set(key, [...(by.get(key) ?? []), x]);
  }
  return [...by.values()];
}

const titleOf = (p: Place, t: TFunction, lang: string) =>
  [placeName(p.name, t), ...p.values.map((v) => `${t(`org.area.quantity.${v.quantity}`, { defaultValue: '' })} ${sayOf(v, t, lang)}`.trim()), ...(p.file && p.values[0] ? [t('orgLocal.fromFile', { time: formatTime(p.values[0].ts, lang) })] : p.silent ? [t('org.area.silent')] : [])].join(' · ');

/** The most important first. The water and what happens have words; the rest says its value to the pointer. */
export function useItems({ places, waters, events, cuts, gusts }: { places: Place[]; waters: Map<number, Water>; events: EventItem[]; cuts: Cut[]; gusts: Gusts }): Item[] {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const reader = useReader();
  const minute = Math.floor(useNow() / 60_000) * 60_000;
  return useMemo(() => {
    const happening = [...events.flatMap((e) => (e.lon == null || e.lat == null ? [] : [{ e, lon: e.lon, lat: e.lat }])), ...cuts.map(({ e, lon, lat }) => ({ e, lon, lat }))];
    // the newest first; only what has just begun, or begins next, has words
    happening.sort((a, b) => Math.abs(minute - Date.parse(a.e.t_start)) - Math.abs(minute - Date.parse(b.e.t_start)));
    const signs = atOnePlace(happening).map((group, i): Item => {
      const { e, lon, lat } = group[0]!;
      const just = i < EVENTS_SAID && Date.parse(e.t_start) >= minute - JUST_MS;
      const told = tell(e, reader);
      return {
        key: `e${e.event_id}`, lon, lat, half: 0.85,
        mark: (
          <span className={css.sign} title={group.map((x) => lineOf(tell(x.e, reader))).join('\n')}>
            <Link to={eventPath(group.map((x) => x.e), true)} aria-label={told.name}>
              <Sign e={e} />
            </Link>
          </span>
        ),
        card: just ? (
          <Link className={css.event} to={eventPath(group.map((x) => x.e), true)}>
            {told.name} <small>{told.when}</small>
            {group.length > 1 && <b> +{group.length - 1}</b>}
          </Link>
        ) : undefined,
      }; // prettier-ignore
    });
    // a station with an open alert for a gust has the icon of the alert in place of its dot, also beside the municipality
    const gusty = stationsOf(gusts);
    const winds = gusts.flatMap(({ item: a }, i): Item[] => {
      if (a.lon == null || a.lat == null) return [];
      const name = placeName(a.place ?? a.title, t);
      const value = a.peak_value != null ? t('board.gusts', { value: measuredIn(a, lang)(a.peak_value) }) : '';
      const to = a.entity_id != null ? `/entities/${a.entity_id}` : '/alerts';
      return [{
        key: `g${a.alert_id}`, lon: a.lon, lat: a.lat, half: 0.95,
        mark: (
          <Link className={css.gust} to={to} title={a.title} aria-label={`${name}, ${value}`}>
            <AlertIcon shape="hazard" glyph="wind" level={a.level} />
          </Link>
        ),
        card: i < GUSTS_SAID ? (
          <Link className={css.event} to={to}>
            {name} <b>{value}</b>
          </Link>
        ) : undefined,
      }]; // prettier-ignore
    });
    // its own before those of the neighbours, and of these only the water has words; what comes from files gives way to the live gauges
    const rank = (p: Place) => (p.silent && p.kind !== 'gauge' ? 20 : 0) + (p.own || p.above ? 0 : 10) + (p.file && p.kind === 'gauge' ? 0.5 : 0) + ORDER.indexOf(p.kind);
    // the water first, then what happens, then the rest
    const sorted = places.filter((p) => !gusty.has(p.id)).filter((p) => p.own || p.above || (BESIDE.has(p.kind) && (!p.silent || p.file))).sort((a, b) => rank(a) - rank(b) || flowOf(b) - flowOf(a));
    const beside = besideSaid(places, waters);
    const nth = new Map<string, number>();
    const few = (p: Place) => {
      const [key, wet] = [`${p.kind}/${p.own}`, p.kind === 'gauge' || p.kind === 'water'];
      nth.set(key, (nth.get(key) ?? 0) + 1);
      return wet || nth.get(key)! <= FEW;
    };
    const drawn = sorted.filter(few);
    const water = (p: Place) => p.kind === 'gauge' || p.kind === 'water';
    const old = (p: Place) => !p.values.some((v) => SAID[p.kind].includes(v.quantity) && ageSeconds(v.ts, minute) <= OLD_S);
    const said = (p: Place) => (p.own ? water(p) && (!old(p) || p.kind === 'gauge') : beside.has(p.id) && !old(p));
    const measured = (list: Place[]) =>
      list.map((p): Item => {
        const tone = { '--tone': toneOfPlace(p, waters.get(p.id)) } as CSSProperties;
        const title = titleOf(p, t, lang);
        return {
          key: `p${p.id}`, lon: p.lon, lat: p.lat, half: 0.48, soft: !(water(p) && p.own),
          beyond: p.above && said(p) ? (
            <svg className={css.arrow} viewBox="0 0 24 24" aria-hidden="true">
              <path d="M2 8.500h10V3l10.500 9L12 21v-5.500H2z" />
            </svg>
          ) : undefined,
          mark: (
            <Link className={css.dot} to={`/entities/${p.id}`} data-small={p.kind === 'other' || undefined} style={tone} title={title} aria-label={title} />
          ),
          card: said(p) ? <PlaceCard place={p} water={waters.get(p.id)} /> : undefined,
        }; // prettier-ignore
      });
    return [...measured(drawn.filter((p) => rank(p) <= 1)), ...winds, ...signs, ...measured(drawn.filter((p) => rank(p) > 1))];
    // `reader` is made anew each second; what it says changes with the minute, as the places do
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [places, waters, events, cuts, gusts, t, lang, minute, reader.nameOf]);
}
