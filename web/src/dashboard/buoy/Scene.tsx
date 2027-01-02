// The sea at the buoy as a drawing: air, surface, water and bottom, each with the few values measured there.
// Waves, depths and distances are to one scale. What is drawn from a value moves with it; the rest is scenery.
import { useMemo, useState, type CSSProperties, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { ageSeconds, formatAge, formatDay, formatNumber, formatShown, formatTime, formatValue } from '../../format';
import { useNow } from '../../hooks';
import { Answer } from '../../components/states';
import { Attribution } from '../../components/Attribution';
import board from '../dashboard.module.css';
import css from './buoy.module.css';
import { beaufort, DEPTHS, flow, lastWhole, meanFlow, point, readingsOf, slotOf, sortOut, useMoment, useReadings, useSea, usual, YEARS_MIN, type Buoy, type Reading } from './data';
import { useWidth } from './parts';

const M = 19; // points for a metre, up and along
const SURFACE = 232;
const BED = SURFACE + 22 * M;
const X = 600; // the buoy
const FLOW_X = 716; // where the arrows of the current begin
const FLOW = 2.2; // points for a cm/s
const y = (depth: number) => SURFACE + depth * M;

/** Cold blue, grey, warm orange: only the two places with a thermometer wear it. */
function warmth(c: number): string {
  const share = Math.min(1, Math.max(0, (c - 7) / 21));
  return share < 0.5
    ? `color-mix(in oklab, #dfe6ea ${share * 200}%, #2f7fe0)`
    : `color-mix(in oklab, #ff7a3c ${share * 200 - 100}%, #dfe6ea)`;
}

/** The sky by the light that the buoy measured: night, dusk or day. */
function sky(par: number | undefined): [string, string] {
  if (par === undefined) return ['#a9cdea', '#dcebf5'];
  if (par < 1) return ['#16233d', '#33486b'];
  if (par < 120) return ['#5b74a3', '#f0b994'];
  return par < 700 ? ['#8fbbe0', '#dbe8f1'] : ['#5aa9e6', '#cfe8f8'];
}

/** The water's edge over the whole width: a period of the wave as long as such a wave is in deep water (1.56 T²). */
function surface(height: number, period: number): { path: string; length: number } {
  const length = Math.max(30, 1.56 * period * period * M);
  const a = Math.max(0.6, (height / 2) * M);
  let d = `M${-length} ${SURFACE}`;
  for (let x = -length; x < 1200 + length; x += length)
    d += `q${length / 4} ${-2 * a} ${length / 2} 0 q${length / 4} ${2 * a} ${length / 2} 0`;
  return { path: d, length };
}

/** Two states: all parts at the last moment they share, and the newest of each, with the ended parts empty.
 *  While all parts report there is only the newest. */
export function Scene({ buoy }: { buoy: Buoy }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const now = useNow();
  const { query, readings, unusable, credits } = useReadings(buoy);
  const { fresh, ended } = useMemo(() => sortOut(readings, now), [readings, now]);
  const whole = ended.size > 0 ? lastWhole(buoy) : null;
  const [newest, setNewest] = useState(false);
  const moment = useMoment(buoy, whole);
  const then = useMemo(() => (moment.data ? readingsOf(moment.data.rows) : null), [moment.data]);
  const past = whole && !newest && !moment.isError;
  return (
    <Answer<unknown> query={past ? moment : query} isEmpty={() => readings.size === 0}>
      {() => (
        <>
          <div className={css.moment}>
            <p>
              {past ? (
                <>
                  <strong>{t('buoy.asOf', { time: formatTime(whole, lang) })}</strong> {t('buoy.asOfWhy', { age: formatAge(ageSeconds(whole, now), lang) })}
                </>
              ) : (
                <strong>{t('buoy.newestOf')}</strong>
              )}
            </p>
            {whole && !moment.isError && (
              <div className={board.segment} role="group" aria-label={t('buoy.when')}>
                <button type="button" aria-pressed={!newest} onClick={() => setNewest(false)}>
                  {formatDay(whole, lang)}
                </button>
                <button type="button" aria-pressed={newest} onClick={() => setNewest(true)}>
                  {t('buoy.newest')}
                </button>
              </div>
            )}
          </div>
          <Drawn buoy={buoy} readings={past ? (then ?? fresh) : fresh} ended={past ? NONE : ended} unusable={past ? NONE : unusable} dated={!past} />
          <Attribution credits={credits} />
        </>
      )}
    </Answer>
  );
}
const NONE = new Map<string, string>();

function Drawn({ buoy, readings, ended, unusable, dated }: {
  buoy: Buoy;
  readings: Map<string, Reading>;
  /** Since when a part has sent nothing. */
  ended: Map<string, string>;
  /** Of when the newest value is that was marked as invalid. */
  unusable: Map<string, string>;
  /** Whether each value needs its own time: not when all are of one moment. */
  dated: boolean;
}) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { ref, width } = useWidth();
  const narrow = width > 0 && width < 820;
  const sea = useSea(buoy);
  const good = (name: string) => {
    const r = readings.get(name);
    return r && !r.broken ? r : undefined;
  };
  const say = (v: number, digits = 1) => formatNumber(v, lang, digits);
  const points = t('buoy.points').split(',');
  const toward = (deg: number) => points[point(deg)]!;

  const wind = good('wind_speed_ms');
  const gust = good('wind_gust_ms');
  const windFrom = good('wind_dir_deg');
  const air = readings.get('air_temp_c');
  const light = good('par_umol_m2s');
  const wave = good('wave_height_mean_m');
  const highest = good('wave_height_max_m');
  const period = good('wave_period_mean_s');
  const waveFrom = good('wave_dir_mean_deg');
  const top = good('sea_temp_3m_c');
  const bottom = good('sea_temp_bottom_c');
  const salt = good('salinity_3m_psu');
  const oxygen = good('dissolved_oxygen_mgl');

  const flows = DEPTHS.map((d) => {
    const e = good(`current_e_${d}m_cms`);
    const n = good(`current_n_${d}m_cms`);
    return e && n && e.ts === n.ts ? { ...flow(e.value, n.value), east: e.value, north: n.value, ts: e.ts } : null;
  });
  const since = (name: string) => {
    const bad = unusable.get(name);
    if (bad) return t('buoy.unusable', { day: formatDay(bad, lang) });
    const ts = ended.get(name);
    return ts && <Ended ts={ts} />;
  };
  const flowing = flows.find((f) => f !== null);
  const upper = meanFlow(flows.slice(0, 6));
  const lower = meanFlow(flows.slice(-6));

  // what is usual on this date, and whether warm water lies on cold: only from two values of one time
  const surfaceRow = sea.data?.rows.get('sea_temp_3m_c');
  const normal = useMemo(
    () => (surfaceRow && top ? usual(surfaceRow, top.ts.slice(0, 4))[slotOf(top.ts)] : null),
    [surfaceRow, top?.ts], // eslint-disable-line react-hooks/exhaustive-deps
  );
  const layers = top && bottom && Math.abs(Date.parse(top.ts) - Date.parse(bottom.ts)) <= 3_600_000 ? { ts: top.ts, by: top.value - bottom.value } : null;

  const water = surface(wave?.value ?? 0, period?.value ?? 3);
  const [above, horizon] = sky(light?.value);
  const night = light !== undefined && light.value < 1;

  const usualWords = () => {
    if (!top || !normal || normal.years < YEARS_MIN) return t('buoy.say.top');
    const by = top.value - normal.middle;
    if (Math.abs(by) < 0.5) return t('buoy.say.topUsual');
    return t(by > 0 ? 'buoy.say.topWarmer' : 'buoy.say.topColder', { by: say(Math.abs(by)) });
  };
  const layerWords = () => {
    if (!layers) return null;
    const day = formatDay(layers.ts, lang);
    const by = say(Math.abs(layers.by));
    if (layers.by >= 3) return t('buoy.say.layered', { day, by });
    if (layers.by >= 1) return t('buoy.say.partly', { day, by });
    return t(layers.by > -1 ? 'buoy.say.mixed' : 'buoy.say.colderTop', { day, by });
  };

  const box = narrow ? '392 26 436 694' : '0 0 1200 720';
  return (
    <div ref={ref}>
    <div className={css.scene} data-narrow={narrow || undefined}>
      <svg viewBox={box} preserveAspectRatio="xMidYMid slice" className={css.drawing} role="img" aria-label={t('buoy.sceneText')}>
        <defs>
          <linearGradient id="buoy-sky" x1="0" x2="0" y1="0" y2="1">
            <stop offset="0" stopColor={above} />
            <stop offset="1" stopColor={horizon} />
          </linearGradient>
          <linearGradient id="buoy-water" x1="0" x2="0" y1="0" y2="1">
            <stop offset="0" stopColor="#3f9fc4" />
            <stop offset="0.22" stopColor="#1f7aa8" />
            <stop offset="0.6" stopColor="#12507d" />
            <stop offset="1" stopColor="#0a2f52" />
          </linearGradient>
          <linearGradient id="buoy-ray" x1="0" x2="0" y1="0" y2="1">
            <stop offset="0" stopColor="#ffffff" stopOpacity="0.2" />
            <stop offset="1" stopColor="#ffffff" stopOpacity="0" />
          </linearGradient>
          <linearGradient id="buoy-bed" x1="0" x2="0" y1="0" y2="1">
            <stop offset="0" stopColor="#8d7a5c" />
            <stop offset="1" stopColor="#4c4335" />
          </linearGradient>
          {[top, bottom].map(
            (r, i) =>
              r && (
                <radialGradient key={i} id={`buoy-warm-${i}`}>
                  <stop offset="0" stopColor={warmth(r.value)} stopOpacity="0.85" />
                  <stop offset="1" stopColor={warmth(r.value)} stopOpacity="0" />
                </radialGradient>
              ),
          )}
          <pattern id="buoy-hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <path d="M0 0V7" stroke="#ffffff" strokeOpacity="0.4" strokeWidth="1.5" />
          </pattern>
          <marker id="buoy-tip" viewBox="0 0 8 8" refX="6" refY="4" markerWidth="5.5" markerHeight="5.5" orient="auto-start-reverse">
            <path d="M0 0.6 7.4 4 0 7.4Z" fill="context-stroke" />
          </marker>
        </defs>

        <rect width="1200" height={SURFACE + 40} fill="url(#buoy-sky)" />
        {night && [[430, 60], [505, 118], [560, 44], [668, 70], [806, 142], [352, 104], [860, 52]].map(([a, b]) => <circle key={a} cx={a} cy={b} r="1.3" fill="#fff" opacity="0.75" />)}
        {/* the coast far behind */}
        <path d={`M0 ${SURFACE + 4}V206q90 -22 170 -12t180 -4 140 14 130 8H760q90 -4 160 -16t150 2 130 -8V${SURFACE + 4}Z`} fill={horizon} style={{ filter: 'brightness(0.78)' }} opacity="0.75" />

        {/* water, its edge as high and as long as the waves measured */}
        <g className={wave && css.waves} style={{ '--length': `${water.length}px` } as CSSProperties}>
          <path d={`${water.path}V${BED + 20}H${-water.length}Z`} fill="url(#buoy-water)" />
          <path d={water.path} fill="none" stroke="#ffffff" strokeOpacity="0.75" strokeWidth="1.6" strokeDasharray={wave ? undefined : '7 7'} />
        </g>
        {!night && [380, 520, 650, 800].map((x, i) => <path key={x} d={`M${x} ${SURFACE + 8}h${34 + i * 6}l${-60 - i * 8} 250h-70Z`} fill="url(#buoy-ray)" />)}

        <path d={`M0 ${BED}q150 -10 300 2t300 0 300 4 300 -6V720H0Z`} fill="url(#buoy-bed)" />
        <g className={css.weed} fill="none" stroke="#4f8a5b" strokeWidth="4" strokeLinecap="round">
          {[418, 432, 447, 512, 797, 812, 340, 868].map((x, i) => (
            <path key={x} d={`M${x} ${BED + 8}q${i % 2 ? 9 : -9} -14 0 -26t0 ${-16 - (i % 3) * 7}`} />
          ))}
        </g>
        <g className={css.fish} fill="#c9e2ee" opacity="0.55">
          {[[436, y(12)], [462, y(12.8)], [429, y(13.4)]].map(([a, b]) => (
            <path key={a} d={`M${a} ${b}q9 -7 20 0l7 -5v10l-7 -5q-11 7 -20 0Z`} />
          ))}
        </g>

        {/* the depth, in metres */}
        <g className={css.depths}>
          {[5, 10, 15, 20].map((d) => (
            <g key={d}>
              <path d={`M${X - 56} ${y(d)}H${X - 44}`} />
              <text x={X - 62} y={y(d) + 5} textAnchor="end">
                {d} m
              </text>
            </g>
          ))}
          <path d={`M${X - 44} ${SURFACE + 14}V${BED}`} />
        </g>

        {/* the two thermometers, and the rope between them */}
        <path d={`M${X} ${SURFACE + 20}V${BED}`} stroke="#d7e3ea" strokeOpacity="0.7" strokeWidth="2" strokeDasharray="1 5" strokeLinecap="round" />
        <path d={`M${X - 20} ${BED + 12}l6 -18h28l6 18Z`} fill="#39434c" />
        {[
          { r: top, at: y(3), id: 0 },
          { r: bottom, at: y(21.2), id: 1 },
        ].map(
          ({ r, at, id }) =>
            !r ? (
              <circle key={id} cx={X} cy={at} r="8" fill="none" stroke="#fff" strokeWidth="2" strokeDasharray="3 3" />
            ) : (
              <g key={id}>
                <circle cx={X} cy={at} r="52" fill={`url(#buoy-warm-${id})`} />
                <circle cx={X} cy={at} r="8" fill={warmth(r.value)} stroke="#fff" strokeWidth="2.5" />
                <text className={css.onWater} x={X + 15} y={at + 6}>
                  {say(r.value)} °C
                </text>
              </g>
            ),
        )}

        {/* the current at each metre, seen from above */}
        {flowing && (
          <g>
            <g className={css.flows}>
              {flows.map((f, i) =>
                f ? (
                  <g key={DEPTHS[i]}>
                    <circle cx={FLOW_X} cy={y(DEPTHS[i]!)} r="2" />
                    <path
                      markerEnd="url(#buoy-tip)"
                      d={`M${FLOW_X} ${y(DEPTHS[i]!)}l${(Math.min(f.speed, 40) * FLOW * Math.sin((f.to * Math.PI) / 180)).toFixed(1)} ${(-Math.min(f.speed, 40) * FLOW * Math.cos((f.to * Math.PI) / 180)).toFixed(1)}`}
                    />
                  </g>
                ) : null,
              )}
            </g>
            <rect x={FLOW_X - 30} y={y(19.5)} width="60" height={3 * M - 6} rx="4" fill="url(#buoy-hatch)" />
            <g className={css.north}>
              <path d={`M${FLOW_X + 88} ${y(3.2)}v-26`} markerEnd="url(#buoy-tip)" />
              <text x={FLOW_X + 88} y={y(3.2) + 16} textAnchor="middle">
                {points[0]}
              </text>
              <path d={`M${FLOW_X + 50} ${y(20.4)}h${20 * FLOW}`} />
              <text x={FLOW_X + 50} y={y(20.4) + 18}>
                {t('buoy.speed', { v: 20 })}
              </text>
            </g>
          </g>
        )}

        {/* the buoy itself */}
        <g className={css.buoy}>
          <path d={`M${X - 9} ${SURFACE + 12}l3 32h12l3 -32Z`} fill="#8f9ba5" />
          <path d={`M${X - 40} ${SURFACE - 8}h80l-9 24q-31 9 -62 0Z`} fill="#f2b90c" />
          <path d={`M${X - 40} ${SURFACE - 8}h80l-3 8h-74Z`} fill="#ffd44d" />
          <path d={`M${X - 24} ${SURFACE - 8}l14 -76h20l14 76M${X - 19} ${SURFACE - 34}h38M${X - 15} ${SURFACE - 58}h30M${X - 24} ${SURFACE - 8}l43 -26M${X + 24} ${SURFACE - 8}l-43 -26M${X - 19} ${SURFACE - 34}l34 -24M${X + 19} ${SURFACE - 34}l-34 -24`} fill="none" stroke="#e8edf0" strokeWidth="3" strokeLinejoin="round" />
          <path d={`M${X - 38} ${SURFACE - 22}l12 -30 10 4 -12 30Z`} fill="#1d3c63" stroke="#dfe7ec" strokeWidth="1.5" />
          <path d={`M${X} ${SURFACE - 84}v-34`} stroke="#e8edf0" strokeWidth="3" />
          <circle cx={X} cy={SURFACE - 88} r="6" fill="#ffe27a" stroke="#c98e00" />
          <g transform={`translate(${X} ${SURFACE - 118})`} stroke="#33424e" strokeWidth="2.5" fill="#33424e">
            <path d="M-15 0H15" />
            <circle cx="-15" r="3.5" />
            <circle cx="15" r="3.5" />
          </g>
        </g>

        {!flowing && (
          <g fill="none" stroke="#fff" strokeOpacity="0.55" strokeWidth="1.5" strokeDasharray="2 2">
            {DEPTHS.map((d) => (
              <circle key={d} cx={FLOW_X} cy={y(d)} r="3" />
            ))}
          </g>
        )}

        {/* where the wind comes from */}
        {wind && windFrom && (
          <g transform="translate(724 104)" className={css.compass}>
            <circle r="46" />
            {[0, 90, 180, 270].map((a) => (
              <path key={a} d="M0 -46v6" transform={`rotate(${a})`} />
            ))}
            <text y="-27" textAnchor="middle">
              {points[0]}
            </text>
            <path className={css.windArrow} d="M0 -31V28" transform={`rotate(${windFrom.value})`} markerEnd="url(#buoy-tip)" />
            <text className={css.windText} y="68" textAnchor="middle">
              {formatValue(wind.value, 'm/s', lang)}
            </text>
          </g>
        )}
      </svg>

      <div className={css.cards}>
        <Part title={t('buoy.inAir')} of={dated ? wind : undefined}>
          {wind && (
            <Fact value={formatValue(wind.value, 'm/s', lang)} name={t('buoy.wind')}>
              {t(`buoy.beaufort.${beaufort(wind.value)}`)}
              {windFrom && `, ${t('buoy.from', { point: toward(windFrom.value) })}`}
              {gust && `; ${t('buoy.gusts', { v: formatShown(gust.value, 'm/s', lang) })}`}
            </Fact>
          )}
          {air?.broken ? (
            <Fact value="–" name={t('buoy.air')}>
              {t('buoy.say.airBroken', { v: say(air.value), day: formatDay(air.ts, lang) })}
            </Fact>
          ) : (
            air ? <Fact value={`${say(air.value)} °C`} name={t('buoy.air')} at={dated ? air.ts : undefined} /> : since('air_temp_c') && <Fact value="–" name={t('buoy.air')}>{since('air_temp_c')}</Fact>
          )}
          {light && (
            <Fact value={t(light.value < 1 ? 'buoy.night' : light.value < 120 ? 'buoy.dusk' : 'buoy.day')} name={t('buoy.light')} at={dated ? light.ts : undefined}>
              {t('buoy.par', { v: say(light.value, 0) })}
            </Fact>
          )}
        </Part>
        <Part title={t('buoy.onSurface')} of={dated ? wave : undefined}>
          {wave ? (
            <Fact value={`${say(wave.value, 2)} m`} name={t('buoy.waves')}>
              {highest && t('buoy.highest', { v: say(highest.value, 2) })}
              {waveFrom && `; ${t('buoy.from', { point: toward(waveFrom.value) })}`}
              {period && `; ${t('buoy.period', { v: say(period.value) })}`}
            </Fact>
          ) : (
            <p className={css.none}>{since('wave_height_mean_m') ?? t('state.noData')}</p>
          )}
        </Part>
        <Part title={t('buoy.inWater')} of={dated ? top : undefined}>
          {top && (
            <Fact value={`${say(top.value)} °C`} name={t('buoy.at3')}>
              {usualWords()} {t('buoy.by', { who: top.by })}
            </Fact>
          )}
          {salt && (
            <Fact value={say(salt.value)} name={t('buoy.salinity')} at={dated ? salt.ts : undefined}>
              {t(salt.value < 35 ? 'buoy.say.fresher' : 'buoy.say.salty')}
            </Fact>
          )}
          {!flowing && since('current_e_2m_cms') && (
            <Fact value="–" name={t('buoy.current')}>
              {since('current_e_2m_cms')}
            </Fact>
          )}
          {flowing && upper && lower && (
            <Fact value={`${say(upper.speed, 0)} cm/s`} name={t('buoy.current')} at={dated ? flowing.ts : undefined}>
              {t('buoy.say.flow', { upper: toward(upper.to), lower: toward(lower.to), speed: say(lower.speed, 0) })}
            </Fact>
          )}
        </Part>
        <Part title={t('buoy.atBottom')} of={dated ? bottom : undefined}>
          {!bottom && since('sea_temp_bottom_c') && (
            <Fact value="–" name={t('buoy.at22')}>
              {since('sea_temp_bottom_c')}
            </Fact>
          )}
          {bottom && (
            <Fact value={`${say(bottom.value)} °C`} name={t('buoy.at22')}>
              {layerWords()}
            </Fact>
          )}
          {oxygen && (
            <Fact value={`${say(oxygen.value)} mg/l`} name={t('buoy.oxygen')} at={dated ? oxygen.ts : undefined}>
              {t('buoy.say.oxygen')}
            </Fact>
          )}
        </Part>
      </div>
    </div>
    <p className={css.note}>{light && t('buoy.skyNote')} {t('buoy.sceneNote')}</p>
    </div>
  );
}

/** NIB has sent nothing since: why, we do not know, so the page does not say that anything is broken. */
function Ended({ ts }: { ts: string }) {
  const { t, i18n } = useTranslation();
  return <>{t('buoy.ended', { day: formatDay(ts, i18n.language) })}</>;
}

/** One of the four places of the drawing; `of` is the value whose time stands over it. */
function Part({ title, of, children }: { title: string; of: Reading | undefined; children: ReactNode }) {
  const { i18n } = useTranslation();
  const now = useNow();
  const age = of ? ageSeconds(of.ts, now) : 0;
  return (
    <section className={css.part}>
      <h3>{title}</h3>
      {of && (
        <p className={css.when} data-old={age > 86_400 || undefined}>
          <time dateTime={of.ts}>{formatTime(of.ts, i18n.language)}</time> · {formatAge(age, i18n.language)}
        </p>
      )}
      <div className={css.facts}>{children}</div>
    </section>
  );
}

/** `at`: when it was measured, where that is not the time over the part. */
function Fact({ value, name, at, children }: { value: string; name: string; at?: string; children?: ReactNode }) {
  const { i18n } = useTranslation();
  const old = ageSeconds(at ?? 0, useNow()) > 86_400;
  return (
    <dl>
      <dt>{name}</dt>
      <dd className={css.value}>{value}</dd>
      {(children || at) && (
        <dd className={css.meaning}>
          {children} {at && <time dateTime={at} data-old={old || undefined}>({(old ? formatDay : formatTime)(at, i18n.language)})</time>}
        </dd>
      )}
    </dl>
  );
}
