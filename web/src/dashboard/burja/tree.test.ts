import { grow, stand } from './tree';

const tip = (push: number, side: number) => {
  const tree = grow(77, 268);
  const at = stand(tree, push, side, () => 0, new Float64Array(tree.length * 3));
  return tree.reduce((sum, _, i) => sum + at[i * 3]!, 0) / tree.length;
};

test('the tree is the same every time and bends with the wind, further in a stronger one', () => {
  expect(grow(77, 268)).toEqual(grow(77, 268));
  expect(tip(0.3, -1)).toBeLessThan(tip(0, -1));
  expect(tip(1, -1)).toBeLessThan(tip(0.3, -1));
  expect(tip(1, 1)).toBeGreaterThan(tip(0, 1));
});
