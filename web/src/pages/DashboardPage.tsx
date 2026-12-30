// One dashboard: its widgets with the reader's filters, which are in the address to be shared; and,
// for those who may, its editor (`/dashboards/new`, `?edit=1`).
import { useTranslation } from 'react-i18next';
import { useParams, useSearchParams } from 'react-router';

import { Link, useGo } from '../components/Link';
import { TabName } from '../components/TabName';
import { useDashboard, useQuantities, type DashboardChange } from '../api/queries';
import { Answer } from '../components/states';
import css from '../dashboard/dashboard.module.css';
import gallery from '../dashboard/gallery.module.css';
import { Editor } from '../dashboard/Editor';
import { ExposureBar } from '../dashboard/exposure';
import { Grid } from '../dashboard/Grid';
import { EMPTY, isPeriod, PERIODS } from '../dashboard/spec';
import { formatTime, plainCode } from '../format';
import { Guard } from '../shell/Guard';
import page from './page.module.css';

const BLANK: DashboardChange = { title_en: '', title_sl: '', access_class: 'restricted', version: 0, spec: EMPTY };
/** Quantities a reader is offered beside the one the dashboard starts with. */
const OFFERED = [
  'air_temperature',
  'precipitation',
  'wind_speed',
  'snow_depth',
  'discharge',
  'water_level',
  'water_temperature',
  'pm10',
  'pm2_5',
  'no2',
  'o3',
];

export function DashboardPage() {
  const slug = useParams().slug!;
  const navigate = useGo();
  if (slug === 'new')
    return (
      <Guard least="analyst">
        <Editor
          slug={null}
          start={BLANK}
          onDone={(saved) => void navigate(saved ? `/dashboards/${saved}` : '/dashboards')}
        />
      </Guard>
    );
  return <One key={slug} slug={slug} />;
}

function One({ slug }: { slug: string }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [params, setParams] = useSearchParams();
  const dashboard = useDashboard(slug, lang);
  const quantities = useQuantities(lang);
  const set = (key: string, value: string | null) =>
    setParams(
      (before) => {
        const p = new URLSearchParams(before);
        if (value === null) p.delete(key);
        else p.set(key, value);
        return p;
      },
      { replace: true },
    );

  return (
    <Answer query={dashboard}>
      {(d) => {
        if (params.get('edit') === '1' && d.may_edit)
          return (
            <Editor
              slug={slug}
              start={{
                title_en: d.title_en ?? '',
                title_sl: d.title_sl ?? '',
                access_class: d.access_class,
                version: d.version,
                spec: d.spec,
              }}
              onDone={() => set('edit', null)}
            />
          );
        const about = lang === 'sl' ? d.spec.about_sl || d.spec.about_en : d.spec.about_en || d.spec.about_sl;
        const own = d.spec.filters;
        const asked = params.get('period');
        const period = isPeriod(asked) ? asked : (own.period ?? '7d');
        const quantity = own.quantity ? (params.get('quantity') ?? own.quantity) : null;
        const usesPeriod = Object.values(d.spec.widgets).some((w) => w.type === 'timeseries' && !w.period);
        return (
          <>
            <TabName name={d.title} />
            <p className={page.crumbs}>
              <Link to="/dashboards">{t('dashboard.title')}</Link>
            </p>
            <div className={css.head}>
              <div>
                <h1>
                  {d.title}
                  {d.spec.draft && <span className={gallery.draft}>{t('dashboard.draft')}</span>}
                </h1>
                {about && <p className={css.answers}>{about}</p>}
              </div>
              <div className={css.tools}>
                {own.quantity && quantity && (
                  <label className={css.choice}>
                    <span>{t('dashboard.quantity')}</span>
                    <select value={quantity} onChange={(e) => set('quantity', e.target.value)}>
                      {[...new Set([own.quantity, quantity, ...OFFERED])].map((code) => (
                        <option key={code} value={code}>
                          {quantities.data?.get(code)?.name ?? plainCode(code)}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                {usesPeriod && (
                  <div className={css.segment} role="group" aria-label={t('dashboard.period')}>
                    {Object.keys(PERIODS).map((p) => (
                      <button key={p} type="button" aria-pressed={p === period} onClick={() => set('period', p)}>
                        {t(`dashboard.periods.${p}`)}
                      </button>
                    ))}
                  </div>
                )}
                {own.hazard && (
                  <>
                    <ExposureBar first={own.hazard} />
                    <Link to="/board">{t('nav.board')}</Link>
                  </>
                )}
                {d.may_edit && (
                  <button type="button" className={page.button} onClick={() => set('edit', '1')}>
                    {t('dashboard.edit')}
                  </button>
                )}
              </div>
            </div>
            {d.spec.layout.length === 0 ? (
              <p className={page.hint}>{t('dashboard.empty')}</p>
            ) : (
              <Grid spec={d.spec} filters={{ period, quantity, hazard: own.hazard ?? null }} />
            )}
            <p className={css.note}>{t('dashboard.updated', { time: formatTime(d.updated_at, lang) })}</p>
          </>
        );
      }}
    </Answer>
  );
}
