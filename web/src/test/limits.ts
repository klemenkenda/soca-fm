// What the real API refuses, for the made-up ones of the tests: a number outside its bounds and too long a list, as
// docs/openapi.json has them. A stub that answers everything hid a page that asked for more than the API gives.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

interface Schema {
  minimum?: number;
  maximum?: number;
  maxItems?: number;
  anyOf?: Schema[];
}
interface Param {
  name: string;
  in: string;
  description?: string;
  schema: Schema;
}
const { paths } = JSON.parse(readFileSync(resolve(process.cwd(), '../docs/openapi.json'), 'utf-8')) as {
  paths: Record<string, Record<string, { parameters?: Param[] }>>;
};
const known = Object.entries(paths).map(([path, methods]) => ({
  // an address without a parameter goes before one with: /series/latest is not /series/{series_id}
  open: path.split('{').length,
  is: new RegExp(`^${path.replace(/\{[^}]+\}/g, '[^/]+')}$`),
  methods,
}));
known.sort((a, b) => a.open - b.open);

/** Why the API would answer 422, or null. */
export function refusal(method: string, address: string): string | null {
  const url = new URL(address);
  const params = known.find((k) => k.is.test(url.pathname))?.methods[method.toLowerCase()]?.parameters ?? [];
  for (const p of params.filter((x) => x.in === 'query')) {
    const given = url.searchParams.getAll(p.name);
    for (const s of [p.schema, ...(p.schema.anyOf ?? [])]) {
      // "up to 1000, as GeoJSON up to 5000": a rule that the schema itself cannot say
      const json = url.searchParams.get('format') === 'geojson' ? undefined : /up to (\d+), as GeoJSON/.exec(p.description ?? '')?.[1];
      const most = Math.min(s.maximum ?? Infinity, json ? Number(json) : Infinity);
      if (given.some((v) => Number(v) > most)) return `${url.pathname}: ${p.name}=${given.join()} is over ${most}`;
      if (given.some((v) => Number(v) < (s.minimum ?? -Infinity))) return `${url.pathname}: ${p.name}=${given.join()} is under ${s.minimum}`;
      if (given.length > (s.maxItems ?? Infinity)) return `${url.pathname}: ${given.length} of ${p.name}, at most ${s.maxItems}`;
    }
  }
  return null;
}
