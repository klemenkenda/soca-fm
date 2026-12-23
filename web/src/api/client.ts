// The one client of the API. Its types are generated from docs/openapi.json (`npm run gen:api`).
import createClient, { type Middleware } from 'openapi-fetch';

import type { components, paths } from './schema';

export type Schemas = components['schemas'];
export type Problem = Schemas['Problem'];

/** An answer of the API that is not a success. */
export class ApiError extends Error {
  readonly status: number;
  readonly problem: Problem | undefined;
  /** Seconds after which the API may be asked again, when it said so. */
  readonly wait: number | undefined;

  constructor(status: number, problem?: Problem, wait?: number) {
    super(problem?.detail ?? problem?.title ?? `HTTP ${status}`);
    this.name = 'ApiError';
    this.status = status;
    this.problem = problem;
    this.wait = wait;
  }
}

let language = 'sl';
/** The language the API names things in; set by the language switch. */
export function setApiLanguage(lang: string): void {
  language = lang;
}

const headers: Middleware = {
  onRequest({ request }) {
    request.headers.set('Accept-Language', language);
    // The API takes a change that rides on the session cookie only with this header.
    if (request.method !== 'GET' && request.method !== 'HEAD') {
      request.headers.set('X-Requested-With', 'soca');
    }
    return request;
  },
};

export const api = createClient<paths>({
  baseUrl: window.location.origin,
  // Looked up at each call, so that tests can replace it.
  fetch: (request) => globalThis.fetch(request),
});
api.use(headers);

/** The body of a successful answer; anything else is thrown as an ApiError. */
export async function unwrap<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await call;
  if (!response.ok || data === undefined) {
    const problem = error && typeof error === 'object' ? (error as Problem) : undefined;
    throw new ApiError(response.status, problem, Number(response.headers.get('Retry-After')) || undefined);
  }
  return data;
}
