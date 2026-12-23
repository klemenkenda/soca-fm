// The form of a question and its answer (D-205), from docs/openapi.json.
import type { components } from '../../api/schema';

type S = components['schemas'];
export type ChatState = S['ChatReady'];
export type Turn = S['ChatTurn'];
export type Block = Turn['blocks'][number];
export type ChartSeries = S['ChatLine'];
export type Table = S['ChatTable'];
export type Method = S['ChatMethod'];
