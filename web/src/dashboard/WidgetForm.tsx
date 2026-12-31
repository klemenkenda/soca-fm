// What a widget shows, chosen in the editor: the fields of its kind, as the API's schema has them.
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { useQuantities, useSeries, useSeriesList, type DashboardWidget } from '../api/queries';
import { plainCode, seriesLabel } from '../format';
import css from './dashboard.module.css';
import { ARRIVALS_VIEWS, TRAINING_VIEWS, BATTERY_VIEWS, BASIN_VIEWS, BED_VIEWS, BURJA_VIEWS, CHARGE_VIEWS, POWER_VIEWS, BUOY_VIEWS, LAKE_VIEWS, RADIATION_VIEWS, SNOW_VIEWS, SUN_VIEWS, MARKET_VIEWS, TOWN_VIEWS, INDICATORS, PERIODS, type Of, type Period } from './spec';

interface Props<W extends DashboardWidget> {
  widget: W;
  onChange: (widget: DashboardWidget) => void;
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className={css.field}>
      <span>{label}</span>
      {children}
    </label>
  );
}

function Select<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: [T, string][];
  onChange: (value: T) => void;
}) {
  return (
    <Field label={label}>
      <select value={value} onChange={(e) => onChange(e.target.value as T)}>
        {options.map(([code, words]) => (
          <option key={code} value={code}>
            {words}
          </option>
        ))}
      </select>
    </Field>
  );
}

/** A whole number between two bounds; what is typed outside them is not taken. */
function Whole({
  label,
  value,
  max,
  onChange,
}: {
  label: string;
  value: number;
  max: number;
  onChange: (value: number) => void;
}) {
  const [typed, setTyped] = useState(String(value));
  return (
    <Field label={label}>
      <input
        type="number"
        min={1}
        max={max}
        value={typed}
        onChange={(e) => {
          setTyped(e.target.value);
          const n = Number(e.target.value);
          if (Number.isInteger(n) && n >= 1 && n <= max) onChange(n);
        }}
        onBlur={() => setTyped(String(value))}
      />
    </Field>
  );
}

export function QuantitySelect({
  label,
  value,
  first,
  onChange,
}: {
  label: string;
  value: string;
  /** The choices before the quantities. */
  first: [string, string][];
  onChange: (code: string) => void;
}) {
  const { i18n } = useTranslation();
  const quantities = useQuantities(i18n.language);
  const all = [...(quantities.data?.values() ?? [])].map((q): [string, string] => [
    q.code,
    q.name ?? plainCode(q.code),
  ]);
  return (
    <Select
      label={label}
      value={value}
      options={[...first, ...all.sort((a, b) => a[1].localeCompare(b[1], i18n.language))]}
      onChange={onChange}
    />
  );
}

function SeriesPicker({ value, onChange }: { value: number; onChange: (id: number) => void }) {
  const { t, i18n } = useTranslation();
  const quantities = useQuantities(i18n.language);
  const [q, setQ] = useState('');
  const asked = q.trim();
  const found = useSeriesList({ q: asked }, asked.length >= 2);
  const chosen = useSeries(value, value > 0);
  const name = (s: {
    place?: string | null;
    quantity?: string | null;
    variable?: string | null;
    name?: string | null;
    name_sl?: string | null;
  }) => {
    const code = s.quantity ?? s.variable ?? '';
    return [s.place, seriesLabel({ name: (i18n.language === 'sl' && s.name_sl) || s.name }, quantities.data?.get(code)?.name ?? plainCode(code))].filter(Boolean).join(': ');
  };
  const items = asked.length >= 2 ? (found.data?.pages.flatMap((p) => p.items) ?? []) : [];
  return (
    <>
      <Field label={t('dashboardEditor.seriesSearch')}>
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} />
      </Field>
      {items.length > 0 && (
        <ul className={css.results} aria-label={t('dashboardEditor.series')}>
          {items.slice(0, 50).map((s) => (
            <li key={s.series_id}>
              <button type="button" aria-pressed={s.series_id === value} onClick={() => onChange(s.series_id)}>
                <span>{name(s)}</span>
                <small>{s.key}</small>
              </button>
            </li>
          ))}
        </ul>
      )}
      {chosen.data && <p className={css.note}>{t('dashboardEditor.chosen', { name: name(chosen.data) })}</p>}
    </>
  );
}

function StatFields({ widget: w, onChange }: Props<Of<'stat'>>) {
  const { t } = useTranslation();
  const { count, series, ...rest } = w;
  const shows = count ?? 'series';
  return (
    <>
      <Select
        label={t('dashboardEditor.shows')}
        value={shows}
        options={[
          ['open_warnings', t('dashboard.counts.open_warnings')],
          ['open_alarms', t('dashboard.counts.open_alarms')],
          ['series', t('dashboardEditor.newest')],
        ]}
        onChange={(v) => onChange(v === 'series' ? { ...rest, series: series ?? 0 } : { ...rest, count: v })}
      />
      {!count && <SeriesPicker value={series ?? 0} onChange={(id) => onChange({ ...rest, series: id })} />}
    </>
  );
}

function Fields({ widget: w, onChange, hasFilter }: Props<DashboardWidget> & { hasFilter: boolean }) {
  const { t } = useTranslation();
  const quantity = (value: string, set: (code: string) => void) => (
    <QuantitySelect
      label={t('dashboard.quantity')}
      value={value}
      first={[['', '–'], ...(hasFilter ? [['$quantity', t('dashboardEditor.filterChoice')] as [string, string]] : [])]}
      onChange={set}
    />
  );
  const top = (value: number | undefined, set: (n: number) => void) => (
    <Whole label={t('dashboardEditor.top')} value={value ?? 10} max={50} onChange={set} />
  );
  switch (w.type) {
    case 'map':
      return quantity(w.quantity, (code) => onChange({ ...w, quantity: code }));
    case 'ranking':
      return (
        <>
          {quantity(w.quantity, (code) => onChange({ ...w, quantity: code }))}
          <Select
            label={t('dashboardEditor.order')}
            value={w.order ?? 'highest'}
            options={[
              ['highest', t('dashboardEditor.highest')],
              ['lowest', t('dashboardEditor.lowest')],
            ]}
            onChange={(order) => onChange({ ...w, order })}
          />
          {top(w.top, (n) => onChange({ ...w, top: n }))}
        </>
      );
    case 'timeseries':
      return (
        <>
          <SeriesPicker value={w.series} onChange={(id) => onChange({ ...w, series: id })} />
          <Select<Period | ''>
            label={t('dashboard.period')}
            value={w.period ?? ''}
            options={[
              ['', t('dashboardEditor.sharedPeriod')],
              ...(Object.keys(PERIODS) as Period[]).map((p): [Period, string] => [p, t(`dashboard.periods.${p}`)]),
            ]}
            onChange={(p) => onChange({ ...w, period: p || undefined })}
          />
        </>
      );
    case 'heat_calendar':
      return <SeriesPicker value={w.series} onChange={(id) => onChange({ ...w, series: id })} />;
    case 'stat':
      return <StatFields widget={w} onChange={onChange} />;
    case 'alert_list':
      return (
        <>
          <Select
            label={t('dashboardEditor.minLevel')}
            value={w.min_level ?? 'warning'}
            options={(['warning', 'alarm'] as const).map((l) => [l, t(`chart.level.${l}`)])}
            onChange={(min_level) => onChange({ ...w, min_level })}
          />
          {top(w.top, (n) => onChange({ ...w, top: n }))}
        </>
      );
    case 'table':
      return top(w.top, (n) => onChange({ ...w, top: n }));
    case 'bar':
      return (
        <>
          <Select
            label={t('dashboardEditor.by')}
            value={w.by ?? 'type'}
            options={[
              ['type', t('dashboardEditor.byType')],
              ['day', t('dashboardEditor.byDay')],
            ]}
            onChange={(by) => onChange({ ...w, by })}
          />
          <Whole
            label={t('dashboardEditor.days')}
            value={w.days ?? 7}
            max={31}
            onChange={(days) => onChange({ ...w, days })}
          />
        </>
      );
    case 'indicator':
      return (
        <>
          <Select
            label={t('dashboardEditor.shows')}
            value={w.code}
            options={INDICATORS.map((c) => [c, t(`indicator.title.${c}`)])}
            onChange={(code) => onChange({ ...w, code })}
          />
          <Select
            label={t('dashboardEditor.view')}
            value={w.view ?? 'both'}
            options={(['both', 'number', 'rows', 'map'] as const).map((v) => [v, t(`dashboardEditor.views.${v}`)])}
            onChange={(view) => onChange({ ...w, view })}
          />
          {top(w.top, (n) => onChange({ ...w, top: n }))}
        </>
      );
    case 'buoy':
      return (
        <Select
          label={t('dashboardEditor.view')}
          value={w.view ?? 'scene'}
          options={BUOY_VIEWS.map((v) => [v, t(`buoy.view.${v}`)])}
          onChange={(view) => onChange({ ...w, view })}
        />
      );
    case 'lake':
      return (
        <Select
          label={t('dashboardEditor.view')}
          value={w.view ?? 'scene'}
          options={LAKE_VIEWS.map((v) => [v, t(`lake.view.${v}`)])}
          onChange={(view) => onChange({ ...w, view })}
        />
      );
    case 'snow':
      return (
        <Select
          label={t('dashboardEditor.view')}
          value={w.view ?? 'scene'}
          options={SNOW_VIEWS.map((v) => [v, t(`snow.view.${v}`)])}
          onChange={(view) => onChange({ ...w, view })}
        />
      );
    case 'river_bed':
      return (
        <Select
          label={t('dashboardEditor.view')}
          value={w.view ?? 'scene'}
          options={BED_VIEWS.map((v) => [v, t(`bed.view.${v}`)])}
          onChange={(view) => onChange({ ...w, view })}
        />
      );

    case 'property_market':
      return (
        <Select
          label={t('dashboardEditor.view')}
          value={w.view ?? 'map'}
          options={MARKET_VIEWS.map((v) => [v, t(`market.view.${v}`)])}
          onChange={(view) => onChange({ ...w, view })}
        />
      );

    case 'river_town':
      return (
        <Select
          label={t('dashboardEditor.view')}
          value={w.view ?? 'scene'}
          options={TOWN_VIEWS.map((v) => [v, t(`town.view.${v}`)])}
          onChange={(view) => onChange({ ...w, view })}
        />
      );

    case 'basin':
      return (
        <Select
          label={t('dashboardEditor.view')}
          value={w.view ?? 'scene'}
          options={BASIN_VIEWS.map((v) => [v, t(`basin.view.${v}`)])}
          onChange={(view) => onChange({ ...w, view })}
        />
      );
    case 'burja':
      return (
        <Select
          label={t('dashboardEditor.view')}
          value={w.view ?? 'scene'}
          options={BURJA_VIEWS.map((v) => [v, t(`burja.view.${v}`)])}
          onChange={(view) => onChange({ ...w, view })}
        />
      );
    case 'battery':
      return (
        <Select
          label={t('dashboardEditor.view')}
          value={w.view ?? 'money'}
          options={BATTERY_VIEWS.map((v) => [v, t(`gridBattery.view.${v}`)])}
          onChange={(view) => onChange({ ...w, view })}
        />
      );
    case 'network_charge':
      return (
        <Select
          label={t('dashboardEditor.view')}
          value={w.view ?? 'clock'}
          options={CHARGE_VIEWS.map((v) => [v, t(`networkCharge.view.${v}`)])}
          onChange={(view) => onChange({ ...w, view })}
        />
      );
    case 'sun_price':
      return (
        <Select
          label={t('dashboardEditor.view')}
          value={w.view ?? 'day'}
          options={SUN_VIEWS.map((v) => [v, t(`sunPrice.view.${v}`)])}
          onChange={(view) => onChange({ ...w, view })}
        />
      );
    case 'power_grid':
      return (
        <Select
          label={t('dashboardEditor.view')}
          value={w.view ?? 'day'}
          options={POWER_VIEWS.map((v) => [v, t(`power.view.${v}`)])}
          onChange={(view) => onChange({ ...w, view })}
        />
      );

    case 'training_data':
      return (
        <Select
          label={t('dashboardEditor.view')}
          value={w.view ?? 'proposal'}
          options={TRAINING_VIEWS.map((v) => [v, t(`training.view.${v}`)])}
          onChange={(view) => onChange({ ...w, view })}
        />
      );

    case 'source_arrivals':
      return (
        <Select
          label={t('dashboardEditor.view')}
          value={w.view ?? 'timeline'}
          options={ARRIVALS_VIEWS.map((v) => [v, t(`arrivals.view.${v}`)])}
          onChange={(view) => onChange({ ...w, view })}
        />
      );

    case 'radiation':
      return (
        <Select
          label={t('dashboardEditor.view')}
          value={w.view ?? 'scene'}
          options={RADIATION_VIEWS.map((v) => [v, t(`radiation.view.${v}`)])}
          onChange={(view) => onChange({ ...w, view })}
        />
      );
    case 'official_warnings':
    case 'exposure_map':
    case 'exposure_summary':
      return null;
    case 'exposure_ranking':
      return top(w.top ?? 15, (n) => onChange({ ...w, top: n }));
    case 'exposure_buildings':
      return top(w.top ?? 50, (n) => onChange({ ...w, top: n }));
    case 'text':
      return (
        <>
          <Field label={t('dashboardEditor.textSl')}>
            <textarea
              rows={5}
              maxLength={5000}
              value={w.md_sl}
              onChange={(e) => onChange({ ...w, md_sl: e.target.value })}
            />
          </Field>
          <Field label={t('dashboardEditor.textEn')}>
            <textarea
              rows={5}
              maxLength={5000}
              value={w.md_en}
              onChange={(e) => onChange({ ...w, md_en: e.target.value })}
            />
          </Field>
          <p className={css.note}>{t('dashboardEditor.textHint')}</p>
        </>
      );
  }
}

export function WidgetForm(props: Props<DashboardWidget> & { hasFilter: boolean }) {
  const { t } = useTranslation();
  const { widget: w, onChange } = props;
  return (
    <>
      <Fields {...props} />
      {(['sl', 'en'] as const).map((lang) => (
        <Field key={lang} label={t(lang === 'sl' ? 'dashboardEditor.ownTitleSl' : 'dashboardEditor.ownTitleEn')}>
          <input
            maxLength={120}
            value={w[`title_${lang}`] ?? ''}
            onChange={(e) => onChange({ ...w, [`title_${lang}`]: e.target.value || undefined })}
          />
        </Field>
      ))}
    </>
  );
}
