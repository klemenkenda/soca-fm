import { ApiError } from '../../api/client';

export type Refusal = 'notSent' | 'nothingMayLeave' | 'notOpen';

/** Why a question was not taken. After 404 and 409 asking again does not help. */
export function whyRefused(e: unknown): Refusal {
  const status = e instanceof ApiError ? e.status : 0;
  return status === 404 ? 'notOpen' : status === 409 ? 'nothingMayLeave' : 'notSent';
}
