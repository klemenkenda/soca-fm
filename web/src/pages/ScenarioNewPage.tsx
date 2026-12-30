// A new scenario: what is flooded or drawn, and where to look. A saved scenario is never changed, so a change of one
// begins here as a copy (`?from=<id>`).
import { lazy, Suspense, useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router';

import { Link, useGo } from '../components/Link';
import { ApiError } from '../api/client';
import { useEntity, useEntitySearch, useMapBase } from '../api/queries';
import {
  isExposure,
  useRunScenario,
  useSaveScenario,
  useScenario,
  type ExposureSpec,
  type Scenario,
} from '../api/scenarios';
import account from '../components/account/account.module.css';
import { Note } from '../components/account/parts';
import { TypeWord } from '../components/map/PlantSign';
import type { Point } from '../components/scenarios/ScenarioMap';
import own from '../components/scenarios/scenarios.module.css';
import { Answer, Loading } from '../components/states';
import { placeName } from '../placeName';
import css from './page.module.css';

const ScenarioMap = lazy(() => import('../components/scenarios/ScenarioMap'));

type Footprint = ExposureSpec['footprint'];
type Polygon = Extract<Footprint, { kind: 'polygon' }>['polygon'];
type Kind = Footprint['kind'];
const KINDS: Kind[] = ['zone', 'polygon', 'buffer'];
const PERIODS = ['Q10', 'Q100', 'Q500'] as const;
const AREA_MAX = 300;

/** The place whose surroundings are looked at. */
function Centre({ id, onPick }: { id: number | null; onPick: (id: number | null) => void }) {
  const { t, i18n } = useTranslation();
  const [q, setQ] = useState('');
  const found = useEntitySearch(q.trim(), i18n.language);
  if (id !== null) return <Chosen id={id} onRemove={() => onPick(null)} />;
  return (
    <div className={own.step}>
      <label className={account.field}>
        {t('scenario.centre')}
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('scenario.centreHint')} />
      </label>
      {q.trim().length >= 2 && found.data && (
        <ul className={own.hits}>
          {found.data.items.length === 0 && <li className={css.hint}>{t('scenario.noPlace')}</li>}
          {found.data.items.map((e) => (
            <li key={e.entity_id}>
              <button type="button" onClick={() => onPick(e.entity_id)}>
                {placeName(e.name, t)}
                <small>
                  <TypeWord type={e.type} kind={e.plant_kind} />
                </small>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Chosen({ id, onRemove }: { id: number; onRemove: () => void }) {
  const { t, i18n } = useTranslation();
  const entity = useEntity(id, i18n.language);
  const name = entity.data ? placeName(entity.data.name, t) : String(id);
  return (
    <div className={account.field}>
      {t('scenario.centre')}
      <ul className={account.chips}>
        <li className={account.chip}>
          {name}
          <button type="button" onClick={onRemove} aria-label={t('scenario.remove', { name })}>
            ×
          </button>
        </li>
      </ul>
    </div>
  );
}

function Form({ from }: { from?: Scenario }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const go = useGo();
  const base = useMapBase();
  const save = useSaveScenario();
  const run = useRunScenario();
  const spec = from && isExposure(from.spec) ? from.spec : undefined;
  const f = spec?.footprint;
  const [title, setTitle] = useState(from ? t('scenario.copyOf', { title: from.title }).slice(0, 200) : '');
  const [description, setDescription] = useState(from?.description ?? '');
  const [kind, setKind] = useState<Kind>(f?.kind ?? 'zone');
  const [period, setPeriod] = useState<(typeof PERIODS)[number]>(f?.kind === 'zone' ? f.scenario : 'Q100');
  // a copied outline is kept whole, with its holes, until somebody changes it
  const [copied, setCopied] = useState<Polygon | null>(f?.kind === 'polygon' ? f.polygon : null);
  const [points, setPoints] = useState<Point[]>(
    f?.kind === 'polygon' ? (f.polygon.coordinates[0]!.slice(0, -1) as Point[]) : [],
  );
  const [centre, setCentre] = useState<number | null>(f?.kind === 'buffer' ? f.entity_id : null);
  const [metres, setMetres] = useState(f?.kind === 'buffer' ? String(f.metres) : '1000');
  const [area, setArea] = useState<number[]>(spec?.area ?? []);

  const change = (next: Point[]) => {
    setCopied(null);
    setPoints(next);
  };
  const distance = Number(metres);
  const footprint: Footprint | null =
    kind === 'zone'
      ? { kind, hazard: 'flood', scenario: period }
      : kind === 'polygon'
        ? points.length < 3
          ? null
          : { kind, polygon: copied ?? { type: 'Polygon', coordinates: [[...points, points[0]!]] } }
        : centre === null || !(distance >= 10 && distance <= 25_000)
          ? null
          : { kind, entity_id: centre, metres: distance };
  const municipalities = [...(base.data?.municipalities ?? [])].sort((a, b) =>
    (a.name ?? '').localeCompare(b.name ?? '', lang),
  );
  const nameOf = (id: number) => municipalities.find((m) => m.entity_id === id)?.name ?? String(id);
  const busy = save.isPending || run.isPending;

  const send = (event: FormEvent) => {
    event.preventDefault();
    if (!footprint || !title.trim()) return;
    save.mutate(
      {
        type: 'exposure',
        title: title.trim(),
        description: description.trim() || null,
        spec: { footprint, area: area.length ? area : null, asset_types: spec?.asset_types ?? null },
      },
      {
        // it is saved even when the run does not start: its page then offers to run it
        onSuccess: (made) =>
          run.mutate(made.scenario_id, {
            onSettled: () => void go(`/scenarios/${made.scenario_id}`, { replace: true }),
          }),
      },
    );
  };

  return (
    <form onSubmit={send}>
      <section className={account.panel}>
        <fieldset className={own.kinds}>
          <legend>{t('scenario.footprint')}</legend>
          {KINDS.map((k) => (
            <label key={k} className={own.kind}>
              <input type="radio" name="kind" value={k} checked={kind === k} onChange={() => setKind(k)} />
              {t(`scenario.kind.${k}.name`)}
              <small>{t(`scenario.kind.${k}.hint`)}</small>
            </label>
          ))}
        </fieldset>
        {kind === 'zone' && (
          <label className={account.field}>
            {t('scenario.period')}
            <select value={period} onChange={(e) => setPeriod(e.target.value as (typeof PERIODS)[number])}>
              {PERIODS.map((p) => (
                <option key={p} value={p}>
                  {t(`scenario.zone.${p}`)}
                </option>
              ))}
            </select>
          </label>
        )}
        {kind === 'polygon' && (
          <div className={own.step}>
            <p className={css.hint}>{t('scenario.drawHint')}</p>
            <Suspense fallback={<Loading />}>
              <ScenarioMap
                base={base.data}
                drawn={points}
                onDraw={(p) => change([...points, p])}
                label={t('scenario.drawMap')}
              />
            </Suspense>
            <div className={account.actions} style={{ marginTop: 0 }}>
              <button
                type="button"
                className={css.button}
                disabled={points.length === 0}
                onClick={() => change(points.slice(0, -1))}
              >
                {t('scenario.undo')}
              </button>
              <button type="button" className={css.button} disabled={points.length === 0} onClick={() => change([])}>
                {t('scenario.clear')}
              </button>
              <span className={css.hint} role="status">
                {t('scenario.corners', { n: points.length })}
              </span>
            </div>
          </div>
        )}
        {kind === 'buffer' && (
          <div className={account.fields}>
            <Centre id={centre} onPick={setCentre} />
            <label className={account.field}>
              {t('scenario.metres')}
              <input
                type="number"
                min={10}
                max={25_000}
                step={10}
                required
                value={metres}
                onChange={(e) => setMetres(e.target.value)}
              />
            </label>
          </div>
        )}
      </section>

      <section className={account.panel}>
        <label className={account.field}>
          {t('scenario.area')}
          <select
            value=""
            disabled={area.length >= AREA_MAX}
            onChange={(e) => setArea([...area, Number(e.target.value)])}
          >
            <option value="">{t(area.length ? 'scenario.addMunicipality' : 'scenario.wholeCountry')}</option>
            {municipalities
              .filter((m) => !area.includes(m.entity_id))
              .map((m) => (
                <option key={m.entity_id} value={m.entity_id}>
                  {m.name}
                </option>
              ))}
          </select>
          <small>{t(kind === 'zone' && area.length === 0 ? 'scenario.areaSlow' : 'scenario.areaHint')}</small>
        </label>
        {area.length > 0 && (
          <ul className={account.chips} style={{ marginTop: 12 }}>
            {area.map((id) => (
              <li key={id} className={account.chip}>
                {nameOf(id)}
                <button
                  type="button"
                  onClick={() => setArea(area.filter((x) => x !== id))}
                  aria-label={t('scenario.remove', { name: nameOf(id) })}
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className={account.panel}>
        <div className={own.step}>
          <label className={account.field}>
            {t('scenario.name')}
            <input value={title} maxLength={200} required onChange={(e) => setTitle(e.target.value)} />
          </label>
          <label className={account.field}>
            {t('scenario.description')}
            <input value={description} maxLength={2000} onChange={(e) => setDescription(e.target.value)} />
          </label>
        </div>
        <div className={account.actions}>
          <button type="submit" className={account.primary} disabled={busy || !footprint || !title.trim()}>
            {t('scenario.saveAndRun')}
          </button>
          <span className={css.hint}>{t(footprint ? 'scenario.kept' : `scenario.kind.${kind}.missing`)}</span>
        </div>
        {save.isError && (
          <Note level="bad">
            {t('scenario.notSaved', {
              reason: save.error instanceof ApiError ? save.error.message : t('state.failed'),
            })}
          </Note>
        )}
      </section>
    </form>
  );
}

export function ScenarioNewPage() {
  const { t } = useTranslation();
  const [params] = useSearchParams();
  const from = Number(params.get('from')) || 0;
  const original = useScenario(from, from > 0);
  return (
    <>
      <p className={css.crumbs}>
        <Link to="/scenarios">{t('scenario.title')}</Link>
      </p>
      <h1>{t('scenario.new')}</h1>
      <p className={css.lead}>{t('scenario.newLead')}</p>
      {from > 0 ? <Answer query={original}>{(data) => <Form from={data} />}</Answer> : <Form />}
    </>
  );
}
