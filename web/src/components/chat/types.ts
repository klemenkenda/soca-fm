// The form of an answer of the helper (D-205), as agreed in draft: once docs/openapi.json has it, the generated types
// take the place of these.
export type Step = 'find' | 'read' | 'compute' | 'write';
export interface Links { type: 'links'; items: { path: string; title: string; note?: string | null }[] }
/** `few_values`: the bars with too few values to be ranked */
export interface ChartSeries { series_id?: number | null; name: string; unit: string; points: [string, number | null][]; few_values?: string[] | null }
export interface Chart { type: 'chart'; kind: 'line' | 'bars'; series: ChartSeries[] }
export interface Table { type: 'table'; columns: { title: string; unit?: string | null }[]; rows: (string | number | null)[][]; more?: number }
export type How =
  | 'latest'
  | 'summary'
  | 'compare'
  | 'mean_by_hour'
  | 'mean_by_weekday'
  | 'mean_by_month'
  | 'mean_by_year'
  | 'mean_by_each_month'
  | 'total_by_year'
  | 'total_by_each_month'
  | 'trend'
  | 'correlation_hours'
  | 'correlation_days'
  | 'extremes_highest'
  | 'extremes_lowest'
  | 'gaps'
  | 'events';
export interface Method {
  type: 'method';
  how: How;
  notes?: 'no_cause'[] | null;
  items: { source: string; title: string; publisher: string; licence?: string | null; licence_url?: string | null; from: string; to: string; n: number; missing?: number | null }[];
}
export type Block = Links | Chart | Table | Method;

export interface Turn {
  id: number;
  question: string;
  lang?: 'sl' | 'en';
  state: 'queued' | 'working' | 'done' | 'failed';
  step?: Step | null;
  outcome?: 'answer' | 'refused' | 'nothing' | null;
  text?: string | null;
  /** `server`: the words are ours, as the values may not leave (`hidden`) or the model's numbers were wrong (`numbers`) */
  written_by?: 'model' | 'server';
  why?: string | null;
  error?: string | null;
  blocks: Block[];
  suggestions: string[];
}

export interface ChatState { ready: boolean; why: 'off' | 'no_key' | 'day' | 'month' | 'person' | null; left_today: number; opens_at: string | null }
