// Plan 15 step 23: the JavaScript the first page loads (the entry and what index.html preloads)
// and the texts of one language, the larger) stays under 300 kB gzipped, and the map's code is not in it.
// Run after the build.
import { readFileSync, readdirSync } from 'node:fs';
import { gzipSync } from 'node:zlib';

const LIMIT = 300 * 1024;
const html = readFileSync('dist/index.html', 'utf8');
const first = [...html.matchAll(/(?:src|href)="\/?(assets\/[^"]+\.js)"/g)].map((m) => m[1]);
const size = (file) => gzipSync(readFileSync(`dist/${file}`)).length;
const assets = readdirSync('dist/assets');
const words = assets.filter((f) => /^(sl|en)-[\w-]+\.js$/.test(f)).map((f) => `assets/${f}`);
const language = words.sort((a, b) => size(b) - size(a))[0];
const total = [...first, ...(language ? [language] : [])].reduce((sum, file) => sum + size(file), 0);
const kb = (n) => `${(n / 1024).toFixed(0)} kB`;
console.log(`first load: ${[...first, language].join(', ')}: ${kb(total)} gzipped (budget ${kb(LIMIT)})`);
const map = assets.filter((f) => /^MapPage-.*\.js$/.test(f));
let failed = false;
if (words.length !== 2 || first.some((f) => words.includes(f))) {
  console.error('each language should be a chunk of its own, loaded when it is in use');
  failed = true;
}
if (total > LIMIT) {
  console.error('over the budget');
  failed = true;
}
if (map.length === 0 || first.some((f) => f.includes('MapPage') || /leaflet/i.test(f))) {
  console.error("the map's code should be a chunk of its own, loaded with the map");
  failed = true;
}
process.exit(failed ? 1 : 0);
