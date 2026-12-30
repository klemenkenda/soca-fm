import { PbfWriter } from 'pbf';
import { expect, test } from 'vitest';

import { FIRST, GROUPS, lookOf } from './entityKinds';
import { decode, thingAt, withinOf, type Thing } from './vectorTiles';

test('a tile is asked for one municipality only where the map is about one', () => {
  expect(withinOf(undefined)).toBe('');
  expect(withinOf(7)).toBe('&municipality=7');
});

/** A tile as the database writes it: one layer, one point with an id and a name. */
function tile(): ArrayBuffer {
  const pbf = new PbfWriter();
  pbf.writeMessage(
    3,
    (_, layer) => {
      layer.writeVarintField(15, 2);
      layer.writeStringField(1, 'entities');
      layer.writeMessage(
        2,
        (_, f) => {
          f.writePackedVarint(2, [0, 0, 1, 1]);
          f.writeVarintField(3, 1);
          f.writePackedVarint(4, [9, 2 * 2048, 2 * 1024]); // move to (2048, 1024) of 4096
        },
        null,
      );
      layer.writeStringField(3, 'id');
      layer.writeStringField(3, 'name');
      layer.writeMessage(4, (_, v) => v.writeVarintField(4, 7), null);
      layer.writeMessage(4, (_, v) => v.writeStringField(1, 'PGD Šentvid'), null);
      layer.writeVarintField(5, 4096);
    },
    null,
  );
  return pbf.finish().slice().buffer as ArrayBuffer;
}

test('a tile gives its things in pixels, with what is known of them', () => {
  expect(decode(tile())).toEqual([
    { kind: 1, parts: [[{ x: 256, y: 128 }]], props: { id: 7, name: 'PGD Šentvid' } },
  ]);
  expect(decode(new ArrayBuffer(0))).toEqual([]);
});

test('under the pointer a point goes before a line, a line before an area, a small area before a large one', () => {
  const area = (id: number, side: number): Thing => ({
    kind: 3,
    parts: [[{ x: 0, y: 0 }, { x: side, y: 0 }, { x: side, y: side }, { x: 0, y: side }]],
    props: { id },
  });
  const line: Thing = { kind: 2, parts: [[{ x: 0, y: 50 }, { x: 100, y: 50 }]], props: { id: 3 } };
  const point: Thing = { kind: 1, parts: [[{ x: 50, y: 50 }]], props: { id: 4 } };
  const all = [area(1, 200), area(2, 100), line, point];
  expect(thingAt(all, { x: 52, y: 51 }, 5)?.props.id).toBe(4);
  expect(thingAt(all, { x: 80, y: 52 }, 5)?.props.id).toBe(3);
  expect(thingAt(all, { x: 80, y: 80 }, 5)?.props.id).toBe(2);
  expect(thingAt(all, { x: 150, y: 150 }, 5)?.props.id).toBe(1);
  expect(thingAt(all, { x: 300, y: 300 }, 5)).toBeNull();
});

test('every type has one group, and a type nobody named yet still has a look', () => {
  const types = GROUPS.flatMap((g) => g.types);
  expect(new Set(types).size).toBe(types.length);
  expect(FIRST.every((c) => types.includes(c))).toBe(true);
  expect(GROUPS.map((g) => g.id)).toContain(lookOf('something_new').group);
});
