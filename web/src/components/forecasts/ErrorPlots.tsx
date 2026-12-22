// The RMSE of forecasts by prediction horizon, in the unit of what is measured: one plot for every unit.
import { useTranslation } from 'react-i18next';

import { useQuantities } from '../../api/queries';
import { formatNumber, formatUnit, plainCode } from '../../format';
import css from './horizon.module.css';
import { HorizonPlot, known } from './HorizonPlot';
import { DEPTH } from './Wells';

/** Two digits: an error is not known to more. */
export const rough = (v: number, lang: string) => formatNumber(Number(v.toPrecision(2)), lang, 3);

export interface ErrorPoint {
  quantity?: string | null;
  unit?: string | null;
  lead_bucket: number;
  rmse?: number | null;
}

const COLOURS = [1, 2, 3, 4, 5, 6, 7, 8].map((i) => `var(--cat-${i})`);

export function ErrorPlots({ errors: given }: { errors: ErrorPoint[] | undefined }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const quantities = useQuantities(lang);
  // after an update the browser may still hold an answer of the version before, without these numbers
  const errors = (given ?? []).filter((e) => Number.isFinite(e.rmse) && known(e.lead_bucket));
  if (errors.length === 0) return null;
  const nameOf = (code: string) =>
    // of the wells there is one quantity, with a long name: the page already says that it is groundwater
    code === DEPTH ? t('forecasts.group.groundwater') : (quantities.data?.get(code)?.name ?? plainCode(code));
  const units = [...new Set(errors.map((e) => e.unit ?? ''))];
  return (
    <>
      <div className={css.plots}>
        {units.map((unit) => {
          const mine = errors.filter((e) => (e.unit ?? '') === unit);
          const codes = [...new Set(mine.map((e) => e.quantity ?? ''))].sort();
          return (
            <HorizonPlot
              key={unit}
              title={codes.length === 1 ? nameOf(codes[0]!) : undefined}
              measure={`RMSE, ${formatUnit(unit)}`}
              format={(v) => rough(v, lang)}
              lines={codes.map((code, i) => ({
                key: code,
                name: nameOf(code),
                colour: codes.length === 1 ? 'var(--accent)' : COLOURS[i % COLOURS.length]!,
                points: mine
                  .filter((e) => (e.quantity ?? '') === code)
                  .map((e) => ({ lead: e.lead_bucket, value: e.rmse! })),
              }))}
            />
          );
        })}
      </div>
      <p>{t('forecasts.rmseIs')}</p>
    </>
  );
}
