// The old town on its island, drawn, and beside it how high the Krka stands: today, on a day of the past, or as the visitor asks.
import { useState } from 'react';

import { Link } from '../../components/Link';
import { useThresholds } from '../../api/queries';
import { Attribution } from '../../components/Attribution';
import { useWidth } from '../buoy/parts';
import css from '../lake/lake.module.css';
import { Timeline } from '../through/Timeline';
import { choose, COMPARABLE, OFFICIAL, REPORTED, SEEN, useChosen, type River } from './data';
import own from './river.module.css';
import { HIGHEST, LOWEST, Staff } from './Staff';
import town from './town.webp';
import { useWords } from './words';

/** Days worth opening at once: the two highest floods since 1959, and the last one. */
const DAYS = ['2010-09-20', '2014-09-14', '2024-10-05'];
/** The part of the picture that is always shown, in its own points: the island. The bridges stand where the script put them. */
const [LEFT, WIDE, HIGH] = [430, 1300, 900];
const BRIDGES = [[731, 435], [1323, 749]] as const;

export function Scene({ river }: { river: River }) {
  const { t, lang, cm, num, day, paper, range } = useWords();
  const { ref, width } = useWidth();
  const index = useChosen(river);
  const [asked, setAsked] = useState<{ level: number; on: number } | null>(null);
  const rules = useThresholds(river.live ?? 0, lang);
  const official = (rules.data?.items ?? []).filter((r) => r.unit === 'cm').map((r) => ({ value: r.value, label: r.label }));

  const measured = river.value(index);
  const what = asked?.on === index ? asked.level : null; // choosing a day ends the question
  const level = what ?? measured;
  const today = index === river.today;
  const narrow = width > 0 && width < 760;
  const staff = narrow ? width : 300;
  const height = narrow ? Math.round(width * 0.74) : Math.min(560, Math.max(430, Math.round((width - staff) * 0.7)));
  const high = level === null ? null : river.asHigh(level);
  const reached = level === null ? [] : REPORTED.filter((r) => level >= r.low);
  const above = level === null ? undefined : official.filter((o) => level >= o.value).at(-1);
  const here = what === null ? SEEN.filter((s) => Math.abs(river.indexOf(s.by.day) - index) <= 1) : [];
  const go = (i: number | null) => {
    setAsked(null);
    choose(i);
  };
  return (
    <div ref={ref}>
      {width > 0 && (
        <>
          <div className={own.scene} data-narrow={narrow || undefined}>
            <div className={css.scene} data-narrow={narrow || undefined}>
              <div className={css.picture} style={{ height }}>
                <svg className={css.land} viewBox={`${LEFT} 0 ${WIDE} ${HIGH}`} preserveAspectRatio="xMidYMid slice" role="img" aria-label={t('town.pictureLabel')}>
                  <image href={town} width="1800" height="900" />
                  {/* the card lies over the northern bridge's sky: its sign hangs below it */}
                  {!narrow &&
                    BRIDGES.map(([x, y], south) => (
                      <g key={x} className={own.sign}>
                        <path d={south ? `M${x} ${y - 6}v-34` : `M${x} ${y + 8}v30`} />
                        <text x={x} y={south ? y - 48 : y + 58} textAnchor="middle">
                          {t('town.bridge')}
                        </text>
                      </g>
                    ))}
                </svg>
                <p className={own.drawn}>{t(reached.length ? 'town.drawnDry' : 'town.drawn')}</p>
              </div>
              <div className={css.cards} aria-live="polite">
                <section className={css.card} data-kind={today && what === null ? 'today' : undefined}>
                  <p className={css.tag}>{t(what !== null ? 'town.asked' : today ? 'town.today' : 'town.mean')}</p>
                  <h3 className={css.day}>{what !== null ? t('town.if') : day(river, index)}</h3>
                  <p className={css.area}>{level === null ? t('town.none') : cm(level)}</p>
                  {high && (
                    <p>
                      {high.days === 0
                        ? t('town.never', { year: COMPARABLE })
                        : t('town.asHigh', { count: high.days, n: num(high.days), years: t('town.years', { count: high.years, n: num(high.years) }), year: COMPARABLE, last: day(river, high.last!) })}
                    </p>
                  )}
                  {above && <p>{t('town.above', { what: above.label })}</p>}
                </section>
              </div>
            </div>
            <figure className={own.gauge}>
              <figcaption>
                <strong>{t('town.gauge')}</strong>
                <span>{t('town.sides')}</span>
              </figcaption>
              <Staff level={level ?? LOWEST} official={official} width={staff} height={narrow ? 380 : height - 74} />
            </figure>
          </div>

          <div className={own.ask}>
            <div className={css.presets}>
              <button type="button" aria-pressed={today && what === null} onClick={() => go(null)}>
                {t('town.now')}
              </button>
              {DAYS.map((d) => (
                <button key={d} type="button" aria-pressed={what === null && index === river.indexOf(d)} onClick={() => go(river.indexOf(d))}>
                  {day(river, river.indexOf(d))}
                </button>
              ))}
            </div>
            <label className={own.level}>
              <span>{t('town.slider')}</span>
              <input
                type="range"
                min={LOWEST}
                max={HIGHEST}
                step={5}
                value={Math.round(level ?? LOWEST)}
                aria-valuetext={cm(level ?? LOWEST)}
                onChange={(e) => setAsked({ level: Number(e.target.value), on: index })}
              />
            </label>
          </div>
          <Timeline
            days={river}
            index={index}
            onChoose={go}
            highest={HIGHEST}
            label={t('town.timeline')}
            say={(i) => `${day(river, i)}: ${river.value(i) === null ? t('town.none') : cm(river.value(i)!)}`}
            gap={(from, to) => t('town.gap', { from, to })}
          />

          {(reached.length > 0 || here.length > 0) && (
            <section className={own.reports}>
              <h3>{t(reached.length ? 'town.reportsAt' : 'town.reportsDay')}</h3>
              <ul>
                {reached.map((r) => (
                  <li key={r.what}>
                    {range(r)}: {t(`town.reported.${r.what}`)}. <Papers of={r.by} />
                  </li>
                ))}
                {here.map((s) => (
                  <li key={s.what}>
                    {t(`town.seen.${s.what}`)} <Papers of={[s.by]} />
                  </li>
                ))}
              </ul>
              <p className={css.small}>{t('town.reportsNote')}</p>
            </section>
          )}
          <div className={css.notes}>
            <p>
              <strong>{t('town.noMap')}</strong> {t('town.noMapWhy')}
              {river.entity !== null && (
                <>
                  {' '}
                  <Link to={`/entities/${river.entity}`}>{t('town.more')}</Link>
                </>
              )}
            </p>
            <details>
              <summary>{t('town.aboutTitle')}</summary>
              <p>{t('town.picture')}</p>
              <p>{t('town.means', { year: COMPARABLE })}</p>
              <p>
                {t('town.peak')} <a href={OFFICIAL.posavje}>{t('town.peakLink')}</a>
              </p>
            </details>
            <p>{t('town.credit')}</p>
          </div>
          <Attribution credits={river.raw.attribution ?? []} />
        </>
      )}
    </div>
  );

  function Papers({ of }: { of: readonly { paper: string; day: string; url: string }[] }) {
    return of.map((p, i) => (
      <span key={p.url}>
        {i > 0 && '; '}
        <a href={p.url}>{paper(p)}</a>
      </span>
    ));
  }
}
