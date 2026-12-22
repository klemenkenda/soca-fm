// The editor of a dashboard: its titles and filters, widgets added, moved, resized and set, saved as
// a new version. What was not saved is asked about before it is thrown away.
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { ApiError } from '../api/client';
import {
  useDashboardVersions,
  useMe,
  useSaveDashboard,
  type DashboardChange,
  type DashboardSpec,
  type DashboardWidget,
} from '../api/queries';
import { hasRole } from '../auth';
import { HAZARDS, type Hazard } from '../components/exposure/choice';
import { formatTime } from '../format';
import page from '../pages/page.module.css';
import css from './dashboard.module.css';
import { Grid } from './Grid';
import { append, settle } from './layout';
import { isComplete, KINDS, NEW, PERIODS, slugOf, type Kind, type Period } from './spec';
import { QuantitySelect, WidgetForm } from './WidgetForm';

const ACCESS = ['internal', 'restricted', 'public'] as const;

export function Editor({
  slug,
  start,
  onDone,
}: {
  /** null: a new dashboard, whose name is chosen here. */
  slug: string | null;
  start: DashboardChange;
  /** The name it was saved under; null: left without saving. */
  onDone: (slug: string | null) => void;
}) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const me = useMe();
  const [draft, setDraft] = useState(start);
  const [name, setName] = useState<string | null>(null); // typed by hand; else it follows the title
  const [selected, setSelected] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const [tried, setTried] = useState(false);
  const [brought, setBrought] = useState<number | null>(null);
  const save = useSaveDashboard();
  const versions = useDashboardVersions(slug ?? '', slug !== null);
  const spec = draft.spec;
  const target = slug ?? name ?? slugOf(draft.title_sl || draft.title_en);
  const dirty = draft !== start;

  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  const set = (change: Partial<DashboardChange>) => setDraft((d) => ({ ...d, ...change }));
  const setSpec = (change: Partial<DashboardSpec>) => setDraft((d) => ({ ...d, spec: { ...d.spec, ...change } }));

  const add = (kind: Kind) => {
    let n = 1;
    while (spec.widgets[`w${n}`]) n += 1;
    const id = `w${n}`;
    const { widget, w, h } = NEW[kind];
    setSpec({
      widgets: { ...spec.widgets, [id]: widget },
      layout: append(spec.layout, id, w, h),
      // a widget on hazards follows the reader's choice of one, so the dashboard has to offer it
      filters: kind.startsWith('exposure_') ? { ...spec.filters, hazard: spec.filters.hazard ?? 'flood' } : spec.filters,
    });
    setSelected(id);
  };
  const remove = (id: string) => {
    const widgets = Object.fromEntries(Object.entries(spec.widgets).filter(([key]) => key !== id));
    setSpec({ widgets, layout: settle(spec.layout.filter((p) => p.id !== id)) });
    setSelected(null);
  };
  const change = (id: string, widget: DashboardWidget) => setSpec({ widgets: { ...spec.widgets, [id]: widget } });
  /** Without the reader's choice, the widgets that followed it have to be given a quantity again. */
  const setFilter = (code: string) => {
    const widgets = Object.fromEntries(
      Object.entries(spec.widgets).map(([id, w]) => [
        id,
        !code && 'quantity' in w && w.quantity === '$quantity' ? { ...w, quantity: '' } : w,
      ]),
    );
    setSpec({ widgets, filters: { ...spec.filters, quantity: code || undefined } });
  };

  const untitled = !draft.title_en.trim() || !draft.title_sl.trim() || !target;
  const unfinished = Object.values(spec.widgets).some((w) => !isComplete(w));
  const submit = () => {
    setTried(true);
    if (untitled || unfinished) return;
    save.mutate({ slug: target, body: draft }, { onSuccess: () => onDone(target) });
  };
  const status = save.error instanceof ApiError ? save.error.status : 0;
  const chosen = selected ? spec.widgets[selected] : undefined;

  return (
    <>
      <div className={css.head}>
        <h1>{(lang === 'sl' ? draft.title_sl : draft.title_en) || t('dashboard.new')}</h1>
        <div className={css.tools}>
          {asking ? (
            <>
              <span>{t('dashboardEditor.discard')}</span>
              <button type="button" className={page.button} onClick={() => onDone(null)}>
                {t('dashboardEditor.discardYes')}
              </button>
              <button type="button" className={page.button} onClick={() => setAsking(false)}>
                {t('dashboardEditor.discardNo')}
              </button>
            </>
          ) : (
            <button type="button" className={page.button} onClick={() => (dirty ? setAsking(true) : onDone(null))}>
              {t('dashboardEditor.cancel')}
            </button>
          )}
          <button type="button" className={`${page.button} ${css.primary}`} disabled={save.isPending} onClick={submit}>
            {t(save.isPending ? 'dashboardEditor.saving' : 'dashboardEditor.save')}
          </button>
        </div>
      </div>
      {tried && untitled && (
        <p role="alert" className={css.error}>
          {t('dashboardEditor.needTitle')}
        </p>
      )}
      {tried && unfinished && (
        <p role="alert" className={css.error}>
          {t('dashboardEditor.unfinished')}
        </p>
      )}
      {save.isError && (
        <p role="alert" className={css.error}>
          {t(
            status === 409
              ? 'dashboardEditor.conflict'
              : status === 403
                ? 'dashboardEditor.refused'
                : 'dashboardEditor.failed',
          )}
        </p>
      )}
      {brought !== null && (
        <p role="status" className={css.note}>
          {t('dashboardEditor.brought', { version: brought })}
        </p>
      )}

      <div className={css.about}>
        <label className={css.field}>
          <span>{t('dashboardEditor.titleSl')}</span>
          <input value={draft.title_sl} maxLength={120} onChange={(e) => set({ title_sl: e.target.value })} />
        </label>
        <label className={css.field}>
          <span>{t('dashboardEditor.titleEn')}</span>
          <input value={draft.title_en} maxLength={120} onChange={(e) => set({ title_en: e.target.value })} />
        </label>
        <label className={css.field}>
          <span>{t('dashboardEditor.aboutSl')}</span>
          <input value={spec.about_sl ?? ''} maxLength={300} onChange={(e) => setSpec({ about_sl: e.target.value || undefined })} />
        </label>
        <label className={css.field}>
          <span>{t('dashboardEditor.aboutEn')}</span>
          <input value={spec.about_en ?? ''} maxLength={300} onChange={(e) => setSpec({ about_en: e.target.value || undefined })} />
        </label>
        {slug === null && (
          <label className={css.field}>
            <span>{t('dashboardEditor.slug')}</span>
            <input
              value={target}
              maxLength={60}
              onChange={(e) => setName(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, '-'))}
              onBlur={() => name !== null && setName(slugOf(name) || null)}
            />
          </label>
        )}
        <label className={css.field}>
          <span>{t('dashboardEditor.access')}</span>
          <select
            value={draft.access_class}
            onChange={(e) => set({ access_class: e.target.value as DashboardChange['access_class'] })}
          >
            {ACCESS.filter((a) => a !== 'public' || a === draft.access_class || hasRole(me.data, 'admin')).map((a) => (
              <option key={a} value={a}>
                {t(`dashboardEditor.accesses.${a}`)}
              </option>
            ))}
          </select>
        </label>
        <label className={css.field}>
          <span>{t('dashboard.period')}</span>
          <select
            value={spec.filters.period ?? '7d'}
            onChange={(e) => setSpec({ filters: { ...spec.filters, period: e.target.value as Period } })}
          >
            {Object.keys(PERIODS).map((p) => (
              <option key={p} value={p}>
                {t(`dashboard.periods.${p}`)}
              </option>
            ))}
          </select>
        </label>
        <label className={css.field}>
          <span>{t('dashboard.category')}</span>
          <select
            value={spec.category ?? ''}
            onChange={(e) => setSpec({ category: (e.target.value || undefined) as DashboardSpec['category'] })}
          >
            {(['situation', 'environment', 'safety', 'infrastructure', 'system'] as const).map((c) => (
              <option key={c} value={c}>
                {t(`dashboard.categories.${c}`)}
              </option>
            ))}
            <option value="">{t('dashboard.categories.other')}</option>
          </select>
        </label>
        <label className={css.check}>
          <input type="checkbox" checked={!!spec.draft} onChange={(e) => setSpec({ draft: e.target.checked || undefined })} />
          <span>{t('dashboardEditor.draft')}</span>
        </label>
        <QuantitySelect
          label={t('dashboardEditor.quantityFilter')}
          value={spec.filters.quantity ?? ''}
          first={[['', t('dashboardEditor.noFilter')]]}
          onChange={setFilter}
        />
        {spec.filters.hazard && (
          <label className={css.field}>
            <span>{t('exposure.hazard')}</span>
            <select
              value={spec.filters.hazard}
              onChange={(e) => setSpec({ filters: { ...spec.filters, hazard: e.target.value as Hazard } })}
            >
              {HAZARDS.map((h) => (
                <option key={h} value={h}>
                  {t(`exposure.hazards.${h}`)}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      <div className={css.editor}>
        <Grid
          spec={spec}
          filters={{ period: spec.filters.period ?? '7d', quantity: spec.filters.quantity ?? null, hazard: spec.filters.hazard ?? null }}
          editing={{ selected, onSelect: setSelected, onLayout: (layout) => setSpec({ layout }) }}
        />
        <aside className={css.panel}>
          <label className={css.field}>
            <span>{t('dashboardEditor.add')}</span>
            <select value="" onChange={(e) => add(e.target.value as Kind)}>
              <option value="" disabled>
                –
              </option>
              {KINDS.map((kind) => (
                <option key={kind} value={kind}>
                  {t(`dashboard.types.${kind}`)}
                </option>
              ))}
            </select>
          </label>
          <h2>{chosen ? t(`dashboard.types.${chosen.type}`) : t('dashboardEditor.settings')}</h2>
          {selected && chosen ? (
            <>
              <WidgetForm
                key={selected}
                widget={chosen}
                hasFilter={!!spec.filters.quantity}
                onChange={(w) => change(selected, w)}
              />
              <button type="button" className={page.button} onClick={() => remove(selected)}>
                {t('dashboardEditor.remove')}
              </button>
            </>
          ) : (
            <p className={css.quiet}>{t('dashboardEditor.pick')}</p>
          )}
          {versions.data && versions.data.items.length > 1 && (
            <details>
              <summary>{t('dashboardEditor.versions')}</summary>
              <ul className={css.results}>
                {versions.data.items.slice(1).map((v) => (
                  <li key={v.version}>
                    <button
                      type="button"
                      aria-label={t('dashboardEditor.bring', { version: v.version })}
                      onClick={() => {
                        set({ spec: v.spec, title_en: v.title_en ?? '', title_sl: v.title_sl ?? '' });
                        setSelected(null);
                        setBrought(v.version);
                      }}
                    >
                      {t('dashboardEditor.versionLine', {
                        version: v.version,
                        time: formatTime(v.saved_at, lang),
                        who: v.saved_by ?? '–',
                      })}
                    </button>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </aside>
      </div>
    </>
  );
}
