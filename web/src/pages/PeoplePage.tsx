// People and groups, for an admin: who has an account, what each may do, and which sources a group opens.
import { Fragment, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router';

import {
  useChangePerson,
  useCreatePerson,
  useDeleteGroup,
  useGroups,
  useGroupSource,
  useInvite,
  useMembership,
  usePeople,
  useResetSecondFactor,
  useSaveGroup,
  type GrantClass,
  type Group,
  type User,
} from '../api/accounts';
import { useSources, type Role } from '../api/queries';
import css from '../components/account/account.module.css';
import { OneTimeLink, PROVIDERS, Refusal, Sure } from '../components/account/parts';
import { Answer } from '../components/states';
import { formatTime } from '../format';
import page from './page.module.css';

const ROLES: Role[] = ['viewer', 'analyst', 'operator', 'admin'];
const CLASSES = ['public', 'restricted', 'internal'] as const;

export function PeoplePage() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const tab = params.get('tab') === 'groups' ? 'groups' : 'people';
  return (
    <>
      <h1>{t('people.title')}</h1>
      <div className={css.tabs} role="group" aria-label={t('people.title')}>
        {(['people', 'groups'] as const).map((which) => (
          <button
            key={which}
            type="button"
            aria-pressed={tab === which}
            onClick={() => setParams(which === 'groups' ? { tab: 'groups' } : {}, { replace: true })}
          >
            {t(`people.tab.${which}`)}
          </button>
        ))}
      </div>
      {tab === 'people' ? <People /> : <Groups />}
    </>
  );
}

function People() {
  const { t, i18n } = useTranslation();
  const people = usePeople();
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState<number>();
  return (
    <>
      <div className={css.head}>
        <p>{t('people.lead')}</p>
        <button type="button" className={css.primary} aria-expanded={adding} onClick={() => setAdding((was) => !was)}>
          {t('people.add')}
        </button>
      </div>
      {adding && <AddPerson onClose={() => setAdding(false)} />}
      <Answer query={people}>
        {({ items }) => (
          <div className={page.scroll}>
            <table className={page.table}>
              <thead>
                <tr>
                  <th>{t('people.person')}</th>
                  <th>{t('people.org')}</th>
                  <th>{t('people.role')}</th>
                  <th>{t('people.groups')}</th>
                  <th>{t('people.ways')}</th>
                  <th>{t('people.lastLogin')}</th>
                </tr>
              </thead>
              <tbody>
                {items.map((u) => (
                  <Fragment key={u.user_id}>
                    <tr className={u.enabled ? undefined : css.off}>
                      <td>
                        <button
                          type="button"
                          className={css.person}
                          aria-expanded={open === u.user_id}
                          onClick={() => setOpen((was) => (was === u.user_id ? undefined : u.user_id))}
                        >
                          {u.login}
                        </button>
                        <span className={page.sub}>{u.name}</span>
                      </td>
                      <td>{u.org}</td>
                      <td>
                        {t(`user.role.${u.role}`)}
                        {!u.enabled && <span className={page.sub}>{t('people.off')}</span>}
                      </td>
                      <td>{u.groups.map((g) => g.name).join(', ') || '–'}</td>
                      <td>{ways(u, t('people.password')) || t('people.notYet')}</td>
                      <td>{u.last_login ? formatTime(u.last_login, i18n.language) : t('people.never')}</td>
                    </tr>
                    {open === u.user_id && (
                      <tr className={css.edit}>
                        <td colSpan={6}>
                          <EditPerson user={u} />
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Answer>
    </>
  );
}

const ways = (u: User, password: string) =>
  [...(u.has_password ? [password] : []), ...u.providers.map((p) => PROVIDERS[p] ?? p)].join(', ');

function RoleField({ value, onChange }: { value: Role; onChange: (role: Role) => void }) {
  const { t } = useTranslation();
  return (
    <label className={css.field}>
      {t('people.role')}
      <select value={value} onChange={(e) => onChange(e.target.value as Role)}>
        {ROLES.map((role) => (
          <option key={role} value={role}>
            {t(`user.role.${role}`)}
          </option>
        ))}
      </select>
      <small>{t(`people.may.${value}`)}</small>
    </label>
  );
}

function AddPerson({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation();
  const create = useCreatePerson();
  const invite = useInvite();
  const [form, setForm] = useState({ login: '', name: '', org: '', email: '' });
  const [role, setRole] = useState<Role>('viewer');
  const field = (key: keyof typeof form, more: object = {}) => (
    <label className={css.field}>
      {t(`people.${key}`)}
      <input value={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.value })} {...more} />
      {key === 'login' && <small>{t('people.loginRule')}</small>}
    </label>
  );
  return (
    <section className={css.panel} aria-label={t('people.add')}>
      <h2>{t('people.add')}</h2>
      {invite.data ? (
        <>
          <OneTimeLink link={invite.data.link} login={form.login} days={invite.data.valid_days} />
          <button type="button" className={page.button} onClick={onClose}>
            {t('people.done')}
          </button>
        </>
      ) : (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            create.mutate(
              { ...form, email: form.email || null, role, data_class: 'public' },
              { onSuccess: ({ user_id }) => invite.mutate(user_id) },
            );
          }}
        >
          <Refusal error={create.error ?? invite.error} />
          <div className={css.fields}>
            {field('login', { required: true, pattern: '[A-Za-z0-9._\\-]+', maxLength: 60, autoCapitalize: 'none' })}
            {field('name', { required: true, maxLength: 120 })}
            {field('org', { required: true, maxLength: 120 })}
            {field('email', { type: 'email', maxLength: 200 })}
            <RoleField value={role} onChange={setRole} />
          </div>
          <div className={css.actions}>
            <button className={css.primary} disabled={create.isPending || create.isSuccess}>
              {t('people.create')}
            </button>
            <button type="button" className={page.button} onClick={onClose}>
              {t('people.cancel')}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}

function EditPerson({ user }: { user: User }) {
  const { t } = useTranslation();
  const change = useChangePerson();
  const invite = useInvite();
  const reset = useResetSecondFactor();
  const groups = useGroups();
  const membership = useMembership();
  const [form, setForm] = useState({
    name: user.name ?? '',
    org: user.org ?? '',
    email: user.email ?? '',
    role: user.role,
    data_class: user.data_class,
  });
  const mine = new Set(user.groups.map((g) => g.group_id));
  return (
    <div className={css.panel}>
      <Refusal error={change.error ?? invite.error ?? reset.error ?? membership.error} />
      {invite.data && <OneTimeLink link={invite.data.link} login={user.login} days={invite.data.valid_days} />}
      <form
        onSubmit={(event) => {
          event.preventDefault();
          change.mutate({ user_id: user.user_id, body: { ...form, email: form.email || null } });
        }}
      >
        <div className={css.fields}>
          {(['name', 'org', 'email'] as const).map((key) => (
            <label key={key} className={css.field}>
              {t(`people.${key}`)}
              <input
                type={key === 'email' ? 'email' : 'text'}
                required={key !== 'email'}
                value={form[key]}
                onChange={(e) => setForm({ ...form, [key]: e.target.value })}
              />
            </label>
          ))}
          <RoleField value={form.role} onChange={(role) => setForm({ ...form, role })} />
          <label className={css.field}>
            {t('people.ceiling')}
            <select
              value={form.data_class}
              onChange={(e) => setForm({ ...form, data_class: e.target.value as User['data_class'] })}
            >
              {CLASSES.map((c) => (
                <option key={c} value={c}>
                  {t(`people.class.${c}`)}
                </option>
              ))}
            </select>
            <small>{t('people.ceilingHint')}</small>
          </label>
        </div>
        <div className={css.actions}>
          <button className={css.primary} disabled={change.isPending}>
            {t(change.isSuccess ? 'people.saved' : 'people.save')}
          </button>
          <button
            type="button"
            className={page.button}
            disabled={!user.enabled || invite.isPending}
            onClick={() => invite.mutate(user.user_id)}
          >
            {t('people.newLink')}
          </button>
          {user.has_second_factor && (
            <Sure ask={t('people.resetSure')} onYes={() => reset.mutate(user.user_id)}>
              {t('people.reset')}
            </Sure>
          )}
          {user.enabled ? (
            <Sure
              ask={t('people.disableSure')}
              onYes={() => change.mutate({ user_id: user.user_id, body: { enabled: false } })}
            >
              {t('people.disable')}
            </Sure>
          ) : (
            <button
              type="button"
              className={page.button}
              onClick={() => change.mutate({ user_id: user.user_id, body: { enabled: true } })}
            >
              {t('people.enable')}
            </button>
          )}
        </div>
      </form>
      <p className={css.legend}>{t('people.groups')}</p>
      {(groups.data?.items ?? []).map((g) => (
        <label key={g.group_id} className={css.check}>
          <input
            type="checkbox"
            checked={mine.has(g.group_id)}
            disabled={membership.isPending}
            onChange={(e) =>
              membership.mutate({ group_id: g.group_id, user_id: user.user_id, member: e.target.checked })
            }
          />
          {g.name}
        </label>
      ))}
      {groups.data?.items.length === 0 && <p className={page.hint}>{t('people.noGroupsYet')}</p>}
    </div>
  );
}

function Groups() {
  const { t } = useTranslation();
  const groups = useGroups();
  const [adding, setAdding] = useState(false);
  return (
    <>
      <div className={css.head}>
        <p>{t('people.groupsLead')}</p>
        <button type="button" className={css.primary} aria-expanded={adding} onClick={() => setAdding((was) => !was)}>
          {t('people.addGroup')}
        </button>
      </div>
      {adding && (
        <section className={css.panel} aria-label={t('people.addGroup')}>
          <GroupForm onClose={() => setAdding(false)} />
        </section>
      )}
      <Answer query={groups}>
        {({ items }) =>
          items.length === 0 ? (
            <p className={page.hint}>{t('people.noGroupsYet')}</p>
          ) : (
            <>
              {items.map((g) => (
                <GroupCard key={g.group_id} group={g} />
              ))}
            </>
          )
        }
      </Answer>
    </>
  );
}

function GroupForm({ group, onClose }: { group?: Group; onClose: () => void }) {
  const { t } = useTranslation();
  const save = useSaveGroup();
  const [name, setName] = useState(group?.name ?? '');
  const [description, setDescription] = useState(group?.description ?? '');
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        save.mutate({ group_id: group?.group_id, name, description }, { onSuccess: onClose });
      }}
    >
      <Refusal error={save.error} />
      <div className={css.fields}>
        <label className={css.field}>
          {t('people.groupName')}
          <input required maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label className={css.field}>
          {t('people.description')}
          <input maxLength={300} value={description} onChange={(e) => setDescription(e.target.value)} />
        </label>
      </div>
      <div className={css.actions}>
        <button className={css.primary} disabled={save.isPending}>
          {t(group ? 'people.save' : 'people.createGroup')}
        </button>
        <button type="button" className={page.button} onClick={onClose}>
          {t('people.cancel')}
        </button>
      </div>
    </form>
  );
}

function GroupCard({ group }: { group: Group }) {
  const { t, i18n } = useTranslation();
  const people = usePeople();
  const sources = useSources(i18n.language);
  const membership = useMembership();
  const access = useGroupSource();
  const remove = useDeleteGroup();
  const [editing, setEditing] = useState(false);
  const [upTo, setUpTo] = useState<GrantClass>('restricted');
  const { group_id } = group;
  const inside = new Set(group.members.map((m) => m.user_id));
  const opened = new Set(group.sources.map((s) => s.source));
  const titleOf = new Map((sources.data?.items ?? []).map((s) => [s.name, s.title]));
  return (
    <section className={css.panel} aria-label={group.name}>
      <Refusal error={membership.error ?? access.error ?? remove.error} />
      {editing ? (
        <GroupForm group={group} onClose={() => setEditing(false)} />
      ) : (
        <div className={css.head}>
          <div>
            <h2 style={{ margin: 0 }}>{group.name}</h2>
            {group.description && <p>{group.description}</p>}
          </div>
          <div className={css.chips}>
            <button type="button" className={page.button} onClick={() => setEditing(true)}>
              {t('people.rename')}
            </button>
            <Sure ask={t('people.deleteSure')} onYes={() => remove.mutate(group_id)}>
              {t('people.delete')}
            </Sure>
          </div>
        </div>
      )}
      <p className={css.legend}>{t('people.members')}</p>
      <ul className={css.chips}>
        {group.members.map((m) => (
          <li key={m.user_id} className={css.chip}>
            {m.name || m.login}
            <button
              type="button"
              aria-label={t('people.takeOut', { name: m.login })}
              onClick={() => membership.mutate({ group_id, user_id: m.user_id, member: false })}
            >
              ×
            </button>
          </li>
        ))}
        <li>
          <select
            className={css.add}
            aria-label={t('people.addMember')}
            value=""
            onChange={(e) => membership.mutate({ group_id, user_id: Number(e.target.value), member: true })}
          >
            <option value="" disabled>
              {t('people.addMember')}
            </option>
            {(people.data?.items ?? [])
              .filter((u) => !inside.has(u.user_id))
              .map((u) => (
                <option key={u.user_id} value={u.user_id}>
                  {u.name ? `${u.name} (${u.login})` : u.login}
                </option>
              ))}
          </select>
        </li>
      </ul>
      <p className={css.legend}>{t('people.sources')}</p>
      <ul className={css.chips}>
        {group.sources.map((s) => (
          <li key={s.source} className={css.chip}>
            {titleOf.get(s.source) ?? s.source}
            <small>{t(`people.class.${s.access_class}`)}</small>
            <button
              type="button"
              aria-label={t('people.close', { name: titleOf.get(s.source) ?? s.source })}
              onClick={() => access.mutate({ group_id, source: s.source })}
            >
              ×
            </button>
          </li>
        ))}
        <li className={css.chips}>
          <select
            className={css.add}
            aria-label={t('people.upTo')}
            value={upTo}
            onChange={(e) => setUpTo(e.target.value as GrantClass)}
          >
            <option value="restricted">{t('people.class.restricted')}</option>
            <option value="internal">{t('people.class.internal')}</option>
          </select>
          <select
            className={css.add}
            aria-label={t('people.addSource')}
            value=""
            onChange={(e) => access.mutate({ group_id, source: e.target.value, upTo })}
          >
            <option value="" disabled>
              {t('people.addSource')}
            </option>
            {(sources.data?.items ?? [])
              .filter((s) => !opened.has(s.name))
              .sort((a, b) => Number(a.access_class === 'public') - Number(b.access_class === 'public'))
              .map((s) => (
                <option key={s.name} value={s.name}>
                  {s.title ?? s.name}
                </option>
              ))}
          </select>
        </li>
      </ul>
    </section>
  );
}
