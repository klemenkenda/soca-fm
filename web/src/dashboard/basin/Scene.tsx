// One winter over the Ljubljana basin: the days as a row of bars, the hours as curves, and the picture that follows them.
import { useMemo, useState } from 'react';

import { Attribution } from '../../components/Attribution';
import { Answer } from '../../components/states';
import { formatShown } from '../../format';
import { useWidth } from '../buoy/parts';
import { at, usePlayer } from '../radiation/data';
import shared from '../radiation/radiation.module.css';
import { hourOf, useWords } from '../radiation/words';
import { useStill } from '../through/still';
import css from './basin.module.css';
import { daysOf, example, HOUR, inverted, usable, useAhead, useHours, useWinters, type Hours, type Usual, type WinterDays, type Winters } from './data';
import { Gauge } from './Gauge';
import type { Weather } from './haze';
import { frameOf, Place, SPOTS } from './Place';
import { Curves, type Ahead } from './Curves';
import { Strip } from './Strip';

export function Scene() {
  const { t } = useWords();
  return <Answer query={useWinters()}>{(d) => (d.winters.length > 0 && d.usual && example(d.winters) ? <Among all={d} usual={d.usual} /> : <p>{t('basin.none')}</p>)}</Answer>;
}

/** Where to begin: a day of a winter at the hour of the morning, or the newest hour there is. */
type Start = { year: number; day: number | null };

function Among({ all, usual }: { all: Winters; usual: Usual }) {
  const { t } = useWords();
  const first = useMemo(() => example(all.winters)!, [all]);
  const newest = all.winters.at(-1)!.year;
  const [start, choose] = useState<Start>(first);
  const hours = useHours(start.year);
  const days = all.winters.find((w) => w.year === start.year)!;
  return (
    <>
      <p className={shared.lead}>{t('basin.lead')}</p>
      <p className={shared.lead}>{t('basin.rule')}</p>
      <div className={shared.chips} data-row="" role="group" aria-label={t('basin.which')}>
        <button type="button" aria-pressed={start.year === newest && start.day === null} onClick={() => choose({ year: newest, day: null })}>
          {t('basin.now')}
        </button>
        <button type="button" aria-pressed={start.year === first.year && start.day === first.day} onClick={() => choose(first)}>
          {t('basin.example')}
        </button>
        {[...usable(all.winters)].reverse().map((w) => (
          <button key={w.year} type="button" aria-pressed={w.year === start.year && start.day !== null && start !== first} onClick={() => choose({ year: w.year, day: example([w])?.day ?? 0 })}>
            {t('basin.winter', { a: w.year, b: String(w.year + 1).slice(2) })}
          </button>
        ))}
      </div>
      <Answer query={hours}>{(h) => <Winter key={`${start.year} ${start.day}`} h={h} days={days} usual={usual} from={start.day} />}</Answer>
      <div className={shared.notes}>
        <p>
          <strong>{t('basin.measured')}</strong> {t('basin.drawn')}
        </p>
        <details>
          <summary>{t('basin.more')}</summary>
          <p>{t('basin.how')}</p>
          <p>{t('basin.dustHow', { first: usual.first, last: usual.last })}</p>
          <p>{t('basin.terrainNotice')}</p>
        </details>
      </div>
      <Attribution credits={all.attribution} />
    </>
  );
}

function Winter({ h, days, usual, from }: { h: Hours; days: WinterDays; usual: Usual; from: number | null }) {
  const { t, lang, num, clock, date } = useWords();
  const { ref, width } = useWidth();
  const still = useStill();
  const ahead = useAhead(h.forecast_of ?? null);
  const narrow = width > 0 && width < 760;
  const height = narrow ? Math.round(width * 0.8) : Math.min(560, Math.round(width * 0.45));
  const first = Date.parse(h.first);
  const measured = h.city.length;
  const list = useMemo(() => daysOf(days), [days]);
  // the forecast goes on where the measurements of the dust end
  const next = useMemo((): Ahead[] => {
    const values = ahead.data?.forecast?.values ?? [];
    return values.flatMap((v) => {
      const i = (Date.parse(v.ts) - first) / HOUR;
      return i >= measured && v.p50 !== null ? [{ i, low: v.p10 ?? v.p50!, middle: v.p50!, high: v.p90 ?? v.p50! }] : [];
    });
  }, [ahead.data, first, measured]);
  const end = Math.max(measured - 1, next.at(-1)?.i ?? 0);
  // the newest hour that has the dust too: it comes a little later than the weather
  const newest = Math.max(0, h.pm10.findLastIndex((v, n) => v != null && h.city[n] != null));
  const begin = from === null ? newest : Math.min(measured - 1, from * 24 + 8);
  const player = usePlayer(end, 5, begin);
  const i = player.time;
  const k = Math.round(i);
  const now = first + i * HOUR;
  const dust = useMemo(() => h.pm10.map((v, n) => v ?? list[Math.floor(n / 24)]?.pm10 ?? null), [h, list]);
  const future = i > measured - 1 ? next.find((n) => n.i === k) : undefined;
  const pm10 = i > measured - 1 ? (future?.middle ?? null) : (dust[k] ?? null);
  const hourly = i > measured - 1 || h.pm10[k] != null;
  const [city, hill, mountain] = [h.city[k] ?? null, h.hill[k] ?? null, h.mountain[k] ?? null];
  const known = i <= measured - 1 && city !== null && mountain !== null;
  const warmer = known ? mountain - city : null;
  const today = list[Math.floor(k / 24)];
  const weather = useMemo((): Weather => {
    const past = Math.min(i, measured - 1);
    return {
      city: at(h.city, past) ?? 2,
      hill: at(h.hill, past) ?? 1,
      mountain: at(h.mountain, past) ?? -6,
      wind: i > measured - 1 ? 1 : (at(h.wind, past) ?? 1),
      rain: i > measured - 1 ? 0 : (h.rain[Math.floor(past)] ?? 0),
      pm10: pm10 ?? at(dust, past) ?? 20,
      known,
      time: now,
    };
  }, [h, dust, i, measured, pm10, known, now]);
  const { scale, left, top } = frameOf(width, height);
  const spot = (p: { x: number; y: number }) => ({ left: (p.x - left) * scale, top: (p.y - top) * scale });
  const degrees = (v: number | null) => (v === null ? '–' : `${num(v, 1)} °C`);
  return (
    <div ref={ref}>
      {width > 0 && (
        <>
          <div className={css.stage} data-narrow={narrow || undefined}>
            <div className={css.picture} style={{ height }}>
              <Place weather={weather} still={still} width={width} height={height} />
              {i <= measured - 1 && (
                <>
                  <span className={css.spot} style={spot(SPOTS.mountain)}>
                    {t('basin.krvavec')} <strong>{degrees(mountain)}</strong>
                  </span>
                  <span className={css.spot} style={spot(SPOTS.city)}>
                    {t('basin.bezigrad')} <strong>{degrees(city)}</strong>
                  </span>
                </>
              )}
            </div>
            <div className={css.over}>
              <section className={css.card} aria-live={player.playing ? 'off' : 'polite'}>
                <p className={css.tag}>{t(i > measured - 1 ? 'basin.ahead' : 'basin.at', { day: date(now) })}</p>
                <h3>{clock(now)}</h3>
                {i > measured - 1 ? (
                  <p>{t('basin.aheadNote')}</p>
                ) : warmer === null ? (
                  <p>{t('basin.gap')}</p>
                ) : (
                  <>
                    <p>
                      <strong>{t(warmer > 0 ? 'basin.lid' : 'basin.noLid')}</strong> {t(warmer > 0 ? 'basin.warmer' : 'basin.colder', { v: num(Math.abs(warmer), 1) })}
                    </p>
                    <p>{t('basin.weather', { hill: degrees(hill), wind: h.wind[k] == null ? '–' : formatShown(h.wind[k], 'm/s', lang), rain: h.rain[k] == null ? '–' : num(h.rain[k], 1) })}</p>
                    {today && inverted(today) !== null && <p>{t(inverted(today) ? 'basin.dayWith' : 'basin.dayWithout')}</p>}
                  </>
                )}
              </section>
              <section className={css.card}>
                <Gauge pm10={pm10} usual={usual} hourly={hourly} forecast={future ? { low: future.low, high: future.high } : null} />
              </section>
            </div>
          </div>
          <p className={css.note}>
            {t('basin.legend')} <a href="https://doi.org/10.5270/ESA-c5d3d65">{t('basin.terrain')}</a>
          </p>
        </>
      )}
      <div className={shared.controls}>
        <button type="button" className={shared.play} onClick={player.toggle}>
          {t(player.playing ? 'lake.pause' : 'lake.play')}
        </button>
        <button type="button" className={shared.second} onClick={() => player.choose(k - 24)}>
          {t('basin.dayBack')}
        </button>
        <button type="button" className={shared.second} onClick={() => player.choose(k + 24)}>
          {t('basin.dayOn')}
        </button>
      </div>
      <Strip days={list} usual={usual} ahead={next} day={Math.floor(k / 24)} onDay={(d) => player.choose(d * 24 + Math.min(23, Math.floor(hourOf(now))))} />
      <Curves h={h} dust={dust} ahead={next} usual={usual} time={i} end={end} onTime={player.choose} />
    </div>
  );
}
