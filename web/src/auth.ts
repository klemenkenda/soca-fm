// Who may see what in the application. The API decides about data; this only hides what would be refused.
import type { Me, Role } from './api/queries';

const ORDER: Role[] = ['viewer', 'analyst', 'operator', 'admin'];

/** True when the caller has at least the role `least`. Nobody (not logged in) has no role. */
export function hasRole(me: Me | undefined, least: Role | undefined): boolean {
  if (!least) return true;
  if (!me || me.anonymous || !me.role) return false;
  return ORDER.indexOf(me.role) >= ORDER.indexOf(least);
}

/** A path of this site to return to after a login: never another site. */
export function safeNext(next: string | null | undefined): string {
  if (!next || !next.startsWith('/') || next.startsWith('//') || next.includes('\\')) return '/';
  return next;
}

export const API = '/api/v1';

declare const __LOGIN_RETURN__: string;

/** The address of a page of the application as the API must name it to come back after a login. */
export function returnPath(page: string): string {
  return __LOGIN_RETURN__ + import.meta.env.BASE_URL.replace(/\/$/, '') + page;
}

/** Where the browser goes to log in with a provider, and comes back to `next`. */
export function loginUrl(provider: string, next: string): string {
  return `${API}/auth/login/${encodeURIComponent(provider)}?next=${encodeURIComponent(next)}`;
}

/** The API's own page that asks for the code of the second factor. */
export function secondFactorUrl(next: string): string {
  return `${API}/auth/second-factor?next=${encodeURIComponent(next)}`;
}
