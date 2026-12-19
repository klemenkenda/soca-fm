"""The road segments of NAP's vehicle data as a network: put points on it, spread counts along it."""
from __future__ import annotations

from collections import defaultdict

import numpy as np

KY = 111195.0
KX = KY * np.cos(np.radians(46.1))


class RoadNet:
    """Both directions of a two-way road are one stretch here (same two ends)."""

    def __init__(self, start, xy, length_m):
        xy = np.asarray(xy, "float64")
        ends = np.round(np.stack([xy[start[:-1]], xy[start[1:] - 1]], 1) * 1e5).astype("int64")   # (n, 2, lat/lon)
        key = ends[:, :, 0] * 10 ** 8 + ends[:, :, 1]
        _, keep = np.unique(np.sort(key, 1), axis=0, return_index=True)
        keep = np.sort(keep)
        self.length = np.maximum(np.asarray(length_m, float)[keep], 5.0)
        self.start, self.stop, self.xy = start[:-1][keep], start[1:][keep], xy
        nodes, at = np.unique(key[keep], return_inverse=True)
        self.ends = at.reshape(-1, 2)                           # node at each end
        self.degree = np.bincount(self.ends.ravel())

    def __len__(self) -> int:
        return len(self.length)

    def nearest(self, lat, lon, within_m: float, step_m: float = 10.0) -> np.ndarray:
        """Index of the nearest stretch of each point, -1 if none is within ``within_m``."""
        n = self.stop - self.start
        pts = np.repeat(self.start - np.r_[0, np.cumsum(n)[:-1]], n) + np.arange(n.sum())
        p, own = self.xy[pts][:, ::-1] * [KX, KY], np.repeat(np.arange(len(self)), n)
        same = own[:-1] == own[1:]
        a, d, own = p[:-1][same], np.diff(p, axis=0)[same], own[:-1][same]
        m = np.maximum(1, np.ceil(np.hypot(*d.T) / step_m)).astype(int)
        i = np.repeat(np.arange(len(a)), m)
        s = a[i] + d[i] * ((np.arange(len(i)) - np.repeat(np.cumsum(m) - m, m) + .5) / m[i])[:, None]   # points along the roads
        own = own[i]

        def cell(q):
            return np.floor(q[:, 0] / within_m).astype("int64") * 10 ** 6 + np.floor(q[:, 1] / within_m).astype("int64")
        c = cell(s); o = np.argsort(c, kind="stable"); c, s, own = c[o], s[o], own[o]
        out = np.full(len(lat), -1, "int32")
        ok = np.nonzero(np.isfinite(lat) & np.isfinite(lon))[0]
        for part in np.array_split(ok, len(ok) // 20000 + 1):
            q = np.c_[lon[part] * KX, lat[part] * KY]
            best = np.full(len(q), within_m ** 2)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    k = cell(q + [dx * within_m, dy * within_m])
                    lo, cnt = np.searchsorted(c, k), np.searchsorted(c, k, "right")
                    cnt = cnt - lo
                    who = np.repeat(np.arange(len(q)), cnt)
                    if not len(who):
                        continue
                    j = np.repeat(lo - (np.cumsum(cnt) - cnt), cnt) + np.arange(len(who))
                    d2 = ((s[j] - q[who]) ** 2).sum(1)
                    r = np.lexsort((d2, who))
                    first = r[np.r_[True, np.diff(who[r]) > 0]]
                    w = who[first]
                    closer = d2[first] < best[w]
                    best[w[closer]] = d2[first][closer]
                    out[part[w[closer]]] = own[j[first][closer]]
        return out

    def spread(self, count, sigma_m: float) -> np.ndarray:
        """Counts per stretch -> smoothed count per km, moving only along connected roads (the total stays)."""
        v, a, b = np.asarray(count, float), self.ends[:, 0], self.ends[:, 1]
        for _ in range(round(2 * (sigma_m / float(np.median(self.length))) ** 2)):   # each pass: half a stretch squared
            node = np.bincount(np.r_[a, b], np.r_[v, v] / 2, len(self.degree)) / self.degree
            v = node[a] + node[b]
        return v / self.length * 1000

    def lines(self, group) -> list[tuple[int, list[int]]]:
        """Stretches with ``group`` >= 0 joined into long lines of one group: (group, [lat, lon, ...] * 1e5), lowest first."""
        at, used = defaultdict(list), np.asarray(group) < 0
        todo = np.nonzero(~used)[0]
        for i in todo.tolist():
            for e in self.ends[i].tolist():
                at[e, int(group[i])].append(i)
        xy = np.round(self.xy * 1e5).astype(int)
        m = self.xy * [KY, KX]                                  # is a stretch bent by more than 2 m in the middle?
        a, b, mid = m[self.start], m[self.stop - 1], m[(self.start + self.stop) // 2]
        bent = np.abs(np.cross(np.c_[b - a, np.zeros(len(a))], np.c_[mid - a, np.zeros(len(a))])[:, 2]) > 2 * np.hypot(*(b - a).T)
        out = []

        def walk(i, node):                                      # points from ``node`` on, as far as the group goes
            pts, g = [], int(group[i])
            while i is not None:
                used[i] = True
                a, b = self.ends[i].tolist()
                p = xy[self.start[i]:self.stop[i]]
                p = p[[0, len(p) // 2, -1]] if bent[i] else p[[0, -1]]
                if a != node:
                    p, b = p[::-1], a
                pts += p[1:].ravel().tolist()
                node = b
                i = next((j for j in at[node, g] if not used[j]), None)
            return pts
        for i in todo.tolist():
            if used[i]:
                continue
            a, b = self.ends[i].tolist()
            head = xy[self.start[i]].tolist()
            fwd = walk(i, a)
            j = next((j for j in at[a, int(group[i])] if not used[j]), None)
            back = walk(j, a) if j is not None else []
            back = [c for k in range(len(back) - 2, -1, -2) for c in back[k:k + 2]]
            out.append((int(group[i]), back + head + fwd))
        return sorted(out, key=lambda x: x[0])
