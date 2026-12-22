// How far off the forecasts of a group usually are: for every quantity a small graph of the mean error, in the unit of
// what is measured, by how far ahead the forecast looks, and beside it the error of a simple guess.
import { Fragment, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { useQuantities, type ForecastGroup } from '../../api/queries';
import { formatNumber, formatUnit, plainCode } from '../../format';
import css from './errors.module.css';
import { DEPTH } from './Wells';

type Errors = ForecastGroup['errors'];

/** Two digits: an error is not known to more. */
export const rough = (v: number, lang: string) => formatNumber(Number(v.toPrecision(2)), lang, 3);

const W = 270;
const H = 132;
const LEFT = 16;
const RIGHT = 254;
const TOP = 18;
const BOTTOM = 108;

function useSay() {
  const { i18n } = useTranslation();
  return (v: number, unit: string | null | undefined) => `${rough(v, i18n.language)} ${formatUnit(unit)}`.trim();
}

/** One quantity. A pointer over a time shows its two numbers above the graph; without one they are those of the end. */
function Graph({ name, points }: { name: string; points: Errors }) {
  const { t } = useTranslation();
  const say = useSay();
  const [over, setOver] = useState<number | null>(null);
  const at = over ?? points.length - 1;
  const chosen = points[at]!;
  const top = Math.max(...points.flatMap((p) => [p.mae, p.mae_reference ?? 0])) || 1;
  const x = (i: number) => (points.length === 1 ? (LEFT + RIGHT) / 2 : LEFT + (i / (points.length - 1)) * (RIGHT - LEFT));
  const y = (v: number) => BOTTOM - (v / top) * (BOTTOM - TOP);
  const line = (values: (number | null | undefined)[]) =>
    values
      .flatMap((v, i) => (v == null ? [] : [`${x(i).toFixed(1)} ${y(v).toFixed(1)}`]))
      .map((p, i) => (i ? 'L' : 'M') + p)
      .join('');
  const wide = (RIGHT - LEFT) / Math.max(points.length - 1, 1);
  return (
    <figure className={css.graph}>
      <figcaption>
        <b>{name}</b>
        <span>
          {t(`forecast.leads.${chosen.lead_bucket}`)}: {t('forecasts.offBy', { value: say(chosen.mae, chosen.unit) })}
          {chosen.mae_reference != null && (
            <>, {t('forecasts.guessOffBy', { value: say(chosen.mae_reference, chosen.unit) })}</>
          )}
        </span>
      </figcaption>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={t('forecasts.graphOf', { quantity: name })}
        onMouseLeave={() => setOver(null)}
      >
        <line className={css.grid} x1={0} x2={W} y1={BOTTOM} y2={BOTTOM} />
        <text x={0} y={BOTTOM - 4}>
          0
        </text>
        <line className={css.at} x1={x(at)} x2={x(at)} y1={TOP - 4} y2={BOTTOM} />
        <path className={css.guess} d={line(points.map((p) => p.mae_reference))} />
        <path className={css.model} d={line(points.map((p) => p.mae))} />
        {points.map((p, i) => (
          <Fragment key={p.lead_bucket}>
            {p.mae_reference != null && <circle className={css.guessDot} cx={x(i)} cy={y(p.mae_reference)} r={4} />}
            <circle className={css.dot} cx={x(i)} cy={y(p.mae)} r={4.5} />
            <text x={x(i)} y={H - 8} textAnchor={points.length === 1 ? 'middle' : i === 0 ? 'start' : i === points.length - 1 ? 'end' : 'middle'}>
              {t(`forecast.leads.${p.lead_bucket}`)}
            </text>
            <rect
              x={x(i) - wide / 2}
              y={0}
              width={wide}
              height={H}
              fill="transparent"
              onMouseEnter={() => setOver(i)}
              onClick={() => setOver(i)}
            />
          </Fragment>
        ))}
      </svg>
    </figure>
  );
}

export function ErrorGraphs({ errors, daily }: { errors: Errors; daily: boolean }) {
  const { t, i18n } = useTranslation();
  const quantities = useQuantities(i18n.language);
  const say = useSay();
  if (errors.length === 0) return null;
  const key = (e: Errors[number]) => `${e.quantity} ${e.unit}`;
  const nameOf = (code: string | null | undefined) =>
    // of the wells there is one quantity, with a long name: the page already says that it is groundwater
    code === DEPTH ? t('forecasts.group.groundwater') : code ? (quantities.data?.get(code)?.name ?? plainCode(code)) : t('forecasts.accuracy');
  const kinds = [...new Set(errors.map(key))].map((k) => errors.filter((e) => key(e) === k));
  const leads = [...new Set(errors.map((e) => e.lead_bucket))].sort((a, b) => a - b);
  return (
    <section aria-label={t('forecasts.usualError')}>
      <p>
        <b>{t('forecasts.usualError')}</b> {t('forecasts.usualErrorIs')}
      </p>
      <ul className={css.legend}>
        <li>
          <svg viewBox="0 0 26 8" aria-hidden="true">
            <path className={css.model} d="M1 4H25" />
          </svg>
          {t('forecasts.ours')}
        </li>
        <li>
          <svg viewBox="0 0 26 8" aria-hidden="true">
            <path className={css.guess} d="M1 4H25" />
          </svg>
          {t(daily ? 'forecasts.guessDaily' : 'forecasts.guess')}
        </li>
      </ul>
      <div className={css.graphs}>
        {kinds.map((points) => (
          <Graph key={key(points[0]!)} name={nameOf(points[0]!.quantity)} points={points} />
        ))}
      </div>
      <details className={css.table}>
        <summary>{t('overview.asTable')}</summary>
        <div className={css.scroll}>
          <table>
            <thead>
              <tr>
                <th>{t('forecasts.ahead')}</th>
                {leads.map((lead) => (
                  <th key={lead}>{t(`forecast.leads.${lead}`)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {kinds.map((points) => (
                <tr key={key(points[0]!)}>
                  <th>{nameOf(points[0]!.quantity)}</th>
                  {leads.map((lead) => {
                    const e = points.find((p) => p.lead_bucket === lead);
                    return (
                      <td key={lead}>
                        {e ? say(e.mae, e.unit) : '–'}
                        {e?.mae_reference != null && ` (${say(e.mae_reference, e.unit)})`}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </section>
  );
}
