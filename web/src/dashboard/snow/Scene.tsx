// The snow at the hut: against a pole with metres, a person and a hut for scale, rising and sinking with the slider.
import { useMemo, useState } from 'react';
import { Link } from 'react-router';

import { Attribution } from '../../components/Attribution';
import { useWidth } from '../buoy/parts';
import css from '../lake/lake.module.css';
import { DAY, usualBySlot, type Usual } from '../through/days';
import { Controls, usePlay } from '../through/play';
import { useStill } from '../through/still';
import { Timeline } from '../through/Timeline';
import { choose, useChosen, useSilentSince, winterSlot, type Snow } from './data';
import own from './snow.module.css';
import { useWords, winterName } from './words';

const GROUND = 556;
const METRE = 45;
const up = (cm: number) => (cm / 100) * METRE;
const FLAKES = Array.from({ length: 70 }, (_, i) => {
  const r = (k: number) => Math.abs(Math.sin(i * 12.9898 + k * 78.233) * 43758.5453) % 1;
  return { x: r(1), y: r(2) * GROUND, r: 1.6 + r(3) * 2.2, late: -r(4) * 9 };
});

/** Triglav and the ridge: scenery. It whitens with the snow at the hut, which is not a measurement of the mountain. */
function Mountain({ width: w, white }: { width: number; white: number }) {
  const mid = w * 0.36;
  const x = (dx: number) => mid + dx * (w / 1200);
  const top = `M${x(-470)} 420L${x(-330)} 300L${x(-255)} 262L${x(-150)} 150L${x(-92)} 118L${x(-40)} 66L${x(6)} 88L${x(64)} 128L${x(150)} 214L${x(262)} 268L${x(400)} 330L${x(620)} 420Z`;
  return (
    <>
      <path d={`M0 420V330L${w * 0.12} 286L${w * 0.24} 330L${w * 0.5} 262L${w * 0.68} 300L${w * 0.86} 236L${w} 292V430H0Z`} fill="#a9b9c6" />
      <path d={top} fill="#8d97a1" />
      <path d={`M${x(-40)} 66L${x(6)} 88L${x(64)} 128L${x(150)} 214L${x(262)} 268L${x(400)} 330L${x(620)} 420H${x(80)}L${x(20)} 260L${x(-14)} 170Z`} fill="#6f7a86" />
      <g opacity={white}>
        <path d={top} fill="#eef4f9" />
        <path d={`M${x(-40)} 66L${x(6)} 88L${x(64)} 128L${x(150)} 214L${x(262)} 268L${x(400)} 330L${x(620)} 420H${x(80)}L${x(20)} 260L${x(-14)} 170Z`} fill="#cbd9e6" />
        <path d={`M${x(-92)} 118l${x(26) - x(0)} 70l${x(-34) - x(0)} 62ZM${x(-12)} 172l${x(24) - x(0)} 54l${x(-6) - x(0)} 40Z`} fill="#8d97a1" />
      </g>
    </>
  );
}

/** A hut of two floors: about 9 m wide and 8 m high, a small one. */
function Hut({ x }: { x: number }) {
  const window_ = (dx: number, cm: number) => (
    <g key={`${dx}-${cm}`}>
      <rect x={x + dx} y={GROUND - up(cm) - 46} width="42" height="46" fill="#f4e3b0" stroke="#fff" strokeWidth="4" />
      <path d={`M${x + dx + 21} ${GROUND - up(cm) - 46}v46`} stroke="#fff" strokeWidth="3" />
      <rect x={x + dx - 15} y={GROUND - up(cm) - 48} width="13" height="50" fill="#a3342f" />
      <rect x={x + dx + 44} y={GROUND - up(cm) - 48} width="13" height="50" fill="#a3342f" />
    </g>
  );
  return (
    <g>
      <rect x={x} y={GROUND - up(560)} width="400" height={up(560)} fill="#d8cdbd" />
      <rect x={x} y={GROUND - up(290)} width="400" height={up(290)} fill="#b9ab98" />
      <path d={`M${x - 24} ${GROUND - up(545)}L${x + 200} ${GROUND - up(800)}L${x + 424} ${GROUND - up(545)}Z`} fill="#59636d" />
      <rect x={x + 70} y={GROUND - up(210)} width="46" height={up(210)} fill="#6b4428" />
      <circle cx={x + 108} cy={GROUND - up(105)} r="3" fill="#e8d9a8" />
      {[window_(166, 90), window_(286, 90), window_(66, 360), window_(178, 360), window_(290, 360)]}
    </g>
  );
}

/** 175 cm, on top of the snow. */
const Person = ({ x }: { x: number }) => (
  <g transform={`translate(${x} ${GROUND})`} strokeLinecap="round" fill="none">
    <path d="M-5 -2L-1 -38M7 -2L1 -38" stroke="#22303c" strokeWidth="7" />
    <path d="M0 -38V-58" stroke="#d2472f" strokeWidth="15" />
    <path d="M-5 -60L-17 -40M5 -60L17 -44" stroke="#d2472f" strokeWidth="5.500" />
    <circle cy="-71.500" r="7" fill="#e9b995" />
    <path d="M-7 -73A7 7 0 0 1 7 -73Z" fill="#2b5b94" />
  </g>
);

/** What the depth is on this date in most years, beside the pole. */
function Bracket({ x, usual, name, font }: { x: number; usual: Usual; name: string; font: { fontSize: number } }) {
  const y = (v: number) => GROUND - up(v);
  return (
    <g className={own.usual}>
      <path d={`M${x + 7} ${y(usual.high)}H${x}V${y(usual.low)}H${x + 7}`} />
      <path d={`M${x - 6} ${y(usual.middle)}H${x + 9}`} strokeWidth="4" />
      <text style={font} x={x - 12} y={y(usual.middle) + 5} textAnchor="end">
        {name}
      </text>
    </g>
  );
}

function Drawing({ depth, fresh, usual, width, height, moving, words }: { depth: number | null; fresh: number; usual: Usual | null; width: number; height: number; moving: boolean; words: string }) {
  const w = Math.round((600 * width) / height);
  const narrow = w < 900;
  const pole = narrow ? w * 0.36 : w * 0.41;
  const hut = narrow ? w * 0.62 : w * 0.57;
  // words keep their size on a telephone, where the picture is small
  const font = { fontSize: (12.5 * 600) / height };
  const move = { transform: `translateY(${-up(depth ?? 0)}px)` };
  return (
    <svg className={css.land} viewBox={`0 0 ${w} 600`} aria-hidden="true">
      <defs>
        <linearGradient id="snow-sky" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#7fb0dd" />
          <stop offset="1" stopColor="#e6eff6" />
        </linearGradient>
        <linearGradient id="snow-cut" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#ffffff" />
          <stop offset="0.12" stopColor="#edf4fb" />
          <stop offset="0.55" stopColor="#c5d9ec" />
        </linearGradient>
      </defs>
      <rect width={w} height="600" fill="url(#snow-sky)" />
      <Mountain width={w} white={Math.min(1, (depth ?? 0) / 80)} />
      <path d={`M0 420Q${w * 0.3} 392 ${w * 0.6} 416T${w} 404V600H0Z`} fill="#8b8f86" />
      <path d={`M0 420Q${w * 0.3} 392 ${w * 0.6} 416T${w} 404V600H0Z`} fill="#dfe9f2" opacity={Math.min(1, (depth ?? 0) / 40)} />
      <Hut x={hut} />
      {depth !== null && depth > 0 && (
        <g className={own.moves} data-moves={moving || undefined} style={move}>
          {/* the surface is highest at the pole, so that a thin cover does not look thicker elsewhere */}
          <path
            d={`M0 ${GROUND + 7}Q${pole * 0.5} ${GROUND + 5} ${pole - 30} ${GROUND}H${pole + 90}Q${hut + 60} ${GROUND + 8} ${hut + 190} ${GROUND + 4}T${w} ${GROUND + 8}V${GROUND + 420}H0Z`}
            fill="url(#snow-cut)"
            fillOpacity="0.94"
          />
        </g>
      )}
      <path d={`M0 ${GROUND}H${w}V600H0Z`} fill="#77796f" />
      <path d={`M0 ${GROUND}H${w}`} stroke="#5d5f56" strokeWidth="2" />
      <g>
        {Array.from({ length: 14 }, (_, k) => (
          <rect key={k} x={pole - 5} y={GROUND - up((k + 1) * 50)} width="10" height={up(50)} fill={k % 2 ? '#fff' : '#d2472f'} stroke="#22303c" strokeWidth="0.800" />
        ))}
        {Array.from({ length: 7 }, (_, k) => (
          <text key={k} style={font} x={pole + 12} y={GROUND - up((k + 1) * 100) + 5} className={own.metre}>
            {k + 1} m
          </text>
        ))}
        {usual && <Bracket x={pole - 20} usual={usual} name={words} font={font} />}
      </g>
      <g className={own.moves} data-moves={moving || undefined} style={move}>
        <Person x={pole + (narrow ? 66 : 92)} />
        {depth !== null && depth > 0 && (
          <path d={`M${pole - 12} ${GROUND}h24`} stroke="#0b2a45" strokeWidth="4" />
        )}
      </g>
      {FLAKES.slice(0, Math.min(FLAKES.length, Math.round(fresh * 1.5))).map((f, i) => (
        <circle key={i} className={own.flake} style={{ animationDelay: `${f.late}s` }} cx={f.x * w} cy={f.y} r={f.r} fill="#fff" />
      ))}
    </svg>
  );
}

export function Scene({ snow }: { snow: Snow }) {
  const { t, lang, day, num, say } = useWords(snow);
  const { ref, width } = useWidth();
  const narrow = width > 0 && width < 760;
  const height = narrow ? Math.round(width * 0.92) : Math.min(600, Math.round(width * 0.52));
  const index = useChosen(snow);
  const still = useStill();
  const value = snow.value(index);
  const fresh = snow.fresh[index] ?? null;
  const mean = snow.mean[index] ?? null;
  const usual = useMemo(() => usualBySlot(snow, winterSlot), [snow]);
  const marks = useMemo(() => {
    const by = [...snow.ranked].sort((a, b) => b.deepest - a.deepest);
    return { most: by[0], least: by.at(-1) };
  }, [snow]);
  const here = usual[winterSlot(snow.date(index))] ?? null;
  // Play from the last day shows the winter with the most snow, from its first month on
  const player = usePlay(snow, index, choose, marks.most ? marks.most.from + 60 : 0);
  const { playing, go } = player;
  const others = useMemo(() => {
    const d = snow.date(index);
    const out = [];
    for (let y = snow.date(0).getUTCFullYear(); y <= snow.date(snow.today).getUTCFullYear(); y++) {
      const i = snow.indexOf(Date.UTC(y, d.getUTCMonth(), d.getUTCDate()));
      const v = i === index || i > snow.today ? null : snow.value(i);
      if (v !== null) out.push(v);
    }
    return out;
  }, [snow, index]);
  const [opened] = useState(() => Date.now());
  const late = Math.floor((opened - snow.date(snow.today).getTime()) / DAY);
  const silent = useSilentSince(opened);
  const kind = value === null ? 'none' : index === snow.today ? 'last' : 'past';
  return (
    <div ref={ref}>
      {width > 0 && (
        <>
          <div className={css.scene} data-narrow={narrow || undefined}>
            <div className={css.picture} style={{ height }} data-depth={value ?? ''}>
              <Drawing
                depth={value}
                fresh={fresh ?? 0}
                usual={here}
                width={width}
                height={height}
                moving={!still && playing === null}
                words={t('snow.usual')}
              />
              {value === null && <p className={css.unknown}>{t('snow.unknownLong')}</p>}
            </div>
            <div className={css.cards} aria-live={playing ? 'off' : 'polite'}>
              <section className={css.card} data-kind={index === snow.today ? 'today' : undefined}>
                <p className={css.tag}>{t(`snow.kind.${kind}`)}</p>
                <h3 className={css.day}>{day(index)}</h3>
                {value !== null && <p className={css.area}>{value === 0 ? t('snow.bareShort') : t('lake.cm', { v: num(value) })}</p>}
                {fresh !== null && value !== null && <p>{fresh > 0 ? t('snow.freshLong', { v: num(fresh) }) : t('snow.noFresh')}</p>}
                {mean !== null && <p>{t('snow.mean', { v: num(mean, 1) })}</p>}
              </section>
              {value !== null && here && (
                <section className={css.card}>
                  <p className={css.tag}>{t('snow.usualTitle')}</p>
                  <p>{t('snow.usualRange', { low: num(here.low), middle: num(here.middle), high: num(here.high) })}</p>
                  <p>{t('snow.less', { n: others.filter((v) => v < value).length, of: others.length })}</p>
                </section>
              )}
            </div>
          </div>
          <Controls days={snow} index={index} player={player} />
          <Timeline
            days={snow}
            index={index}
            onChoose={go}
            say={say}
            label={t('snow.slider')}
            highest={700}
            gap={(from, to) => t('snow.gap', { from, to })}
            now={t('snow.last')}
          />
          <div className={css.presets}>
            <button type="button" onClick={() => go(null)} aria-pressed={index === snow.today}>{t('snow.preset.last', { day: day(snow.today, 'medium') })}</button>
            {marks.most && (
              <button type="button" onClick={() => go(marks.most!.on)} aria-pressed={index === marks.most.on}>
                {t('snow.preset.most', { day: day(marks.most.on, 'medium'), v: num(marks.most.deepest) })}
              </button>
            )}
            {marks.least && (
              <button type="button" onClick={() => go(marks.least!.on)} aria-pressed={index === marks.least.on}>
                {t('snow.preset.least', { winter: winterName(marks.least.year), v: num(marks.least.deepest) })}
              </button>
            )}
          </div>
          <div className={css.notes}>
            <p>
              <strong>{t('snow.measured')}</strong> {t('snow.lastIs', { day: day(snow.today) })}{late >= 4 && ` ${t('snow.behind', { n: late })}`}
              {snow.entity !== null && (
                <>
                  {' '}
                  <Link to={`/entities/${snow.entity}`}>{t('snow.more')}</Link>
                </>
              )}
            </p>
            {silent && (
              <p>
                {t('snow.silent', { time: new Intl.DateTimeFormat(lang === 'sl' ? 'sl-SI' : 'en-GB', { dateStyle: 'long', timeStyle: 'short', timeZone: 'Europe/Ljubljana' }).format(new Date(silent)) })}
              </p>
            )}
            <details>
              <summary>{t('snow.about')}</summary>
              <p>{t('snow.how')}</p>
              <p>{t('snow.zero')}</p>
              <p>{t('snow.sceneNote')}</p>
              <p>{t('snow.noForecast')}</p>
            </details>
          </div>
          <Attribution credits={snow.raw.attribution ?? []} />
        </>
      )}
    </div>
  );
}
