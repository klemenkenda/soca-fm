// The form of an answer of the helper (D-205), as agreed in draft: once docs/openapi.json has it, the generated types
// take the place of these.
export type Step = 'find' | 'read' | 'compute' | 'write';
export interface Links { type: 'links'; items: { path: string; title: string; note?: string | null }[] }
export interface ChartSeries { series_id?: number | null; name: string; unit: string; points: [string, number | null][] }
export interface Chart { type: 'chart'; kind: 'line' | 'bars'; series: ChartSeries[] }
export interface Table { type: 'table'; columns: { title: string; unit?: string | null }[]; rows: (string | number | null)[][]; more?: number }
export interface Method {
  type: 'method';
  how: 'as_is' | 'mean_by_month';
  items: { source: string; publisher: string; licence?: string | null; licence_url?: string | null; from: string; to: string; n: number; missing?: number | null }[];
}
export type Block = Links | Chart | Table | Method;

export interface Turn {
  id: number;
  question: string;
  state: 'queued' | 'working' | 'done' | 'failed';
  step?: Step | null;
  outcome?: 'answer' | 'refused' | 'nothing' | null;
  text?: string | null;
  /** `server`: the words are ours, as the values may not leave (`hidden`) or the model's numbers were wrong (`numbers`) */
  written_by?: 'model' | 'server';
  why?: 'hidden' | 'numbers' | null;
  blocks: Block[];
  suggestions: string[];
}

export interface ChatState { ready: boolean; why: 'off' | 'day' | 'month' | 'person' | null; left_today: number; opens_at: string | null }
