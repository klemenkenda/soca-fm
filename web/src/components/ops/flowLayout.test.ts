import { layout, NODE_W } from './flowLayout';

const nodes = [
  { id: 'domain:a', column: 0, records: 60 },
  { id: 'domain:b', column: 0, records: 40 },
  { id: 'store:db', column: 1, records: 70 },
  { id: 'store:lake', column: 1, records: 30 },
];
const links = [
  { source: 'domain:a', target: 'store:db', records: 50 },
  { source: 'domain:a', target: 'store:lake', records: 10 },
  { source: 'domain:b', target: 'store:db', records: 20 },
  { source: 'domain:b', target: 'store:lake', records: 20 },
  { source: 'domain:b', target: 'nowhere', records: 5 },
];

test('the nodes of a column are stacked to one scale and the bands fill them', () => {
  const { boxes, bands, step, height } = layout(nodes, links, 512, 216);
  const box = Object.fromEntries(boxes.map((b) => [b.id, b]));
  expect(step).toBe(500);
  expect(height).toBe(216);
  expect(box['domain:a']).toMatchObject({ x: 0, y: 0, h: 120 }); // (216 - one gap of 16) / 100 records = 2 a record
  expect(box['domain:b']).toMatchObject({ x: 0, y: 136, h: 80 });
  expect(box['store:lake']).toMatchObject({ x: 500, y: 156, h: 60 });
  expect(bands.map((b) => b.key).sort()).toEqual(
    ['domain:a>store:db', 'domain:a>store:lake', 'domain:b>store:db', 'domain:b>store:lake'].sort(),
  ); // a band to a node that is not drawn is left out
  const first = bands.find((b) => b.key === 'domain:a>store:db')!;
  expect(first.path.startsWith(`M${NODE_W},0 `)).toBe(true);
  const last = bands.find((b) => b.key === 'domain:b>store:lake')!;
  expect(last.path).toContain('500,176 '); // it enters the lake below the 10 records from a
});

test('an empty diagram is drawn as nothing', () => {
  expect(layout([], [], 500, 200)).toMatchObject({ boxes: [], bands: [] });
});

test('bands of two groups between the same nodes lie side by side', () => {
  const two = [
    { source: 'domain:a', target: 'store:db', records: 30, group: 'water' },
    { source: 'domain:a', target: 'store:db', records: 20, group: 'energy' },
  ];
  const { bands } = layout(nodes.slice(0, 3), two, 512, 216);
  expect(bands.map((b) => b.key)).toEqual(['domain:a>store:db>energy', 'domain:a>store:db>water']);
  expect(bands[0]!.path.startsWith(`M${NODE_W},0 `)).toBe(true);
  expect(bands[1]!.path.startsWith(`M${NODE_W},${bands[1]!.path.split(',')[1]!.split(' ')[0]}`)).toBe(true);
  expect(bands[1]!.path).not.toBe(bands[0]!.path);
});
