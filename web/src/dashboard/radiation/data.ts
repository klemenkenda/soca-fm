// Natural radiation and the weather (D-155). The network states no licence: who has no grant gets `allowed: false`.
import { useQuery } from '@tanstack/react-query';
import { useCallback, useEffect, useRef, useState } from 'react';

import { api, unwrap, type Schemas } from '../../api/client';

export type RainCase = Schemas['RainCase'];
export type SnowSeason = Schemas['SnowSeason'];
export type NightPlace = Schemas['NightPlace'];
export type Network = Schemas['RadiationStations'];
export type Usual = Schemas['UsualLevel'];

const LONG = { staleTime: 3_600_000 };
export const useRains = () => useQuery({ queryKey: ['radiation', 'rain'], queryFn: () => unwrap(api.GET('/api/v1/radiation/rain')), ...LONG });
export const useWinters = () => useQuery({ queryKey: ['radiation', 'snow'], queryFn: () => unwrap(api.GET('/api/v1/radiation/snow')), ...LONG });
export const useNights = () => useQuery({ queryKey: ['radiation', 'nights'], queryFn: () => unwrap(api.GET('/api/v1/radiation/nights')), ...LONG });
export const useNetwork = () => useQuery({ queryKey: ['radiation', 'stations'], queryFn: () => unwrap(api.GET('/api/v1/radiation/stations')), ...LONG });
export const useRules = () => useQuery({ queryKey: ['radiation', 'rules'], queryFn: () => unwrap(api.GET('/api/v1/radiation/rules')), ...LONG });

type Values = readonly (number | null | undefined)[];

/** The middle of some values, and where 8 of 10 of them lie. */
export function levelOf(values: Values): Usual {
  const some = values.filter((v): v is number => v != null).sort((a, b) => a - b);
  const of = (share: number) => some[Math.round(share * (some.length - 1))] ?? 0;
  return { low: of(0.1), middle: of(0.5), high: of(0.9) };
}

/** A row of values at a place between two of them; over a gap it goes on from the last one before it. */
export function at(values: Values, i: number): number | null {
  const a = Math.min(values.length - 1, Math.max(0, Math.floor(i)));
  let [before, after] = [a, a + 1];
  while (before >= 0 && values[before] == null) before--;
  while (after < values.length && values[after] == null) after++;
  const [from, to] = [values[before] ?? null, values[after] ?? null];
  if (from === null || to === null) return from ?? to;
  return from + (to - from) * Math.min(1, Math.max(0, (i - before) / (after - before)));
}

/** From 0 to `end`, at `rate` a second while it plays. */
export function usePlayer(end: number, rate: number, first = 0) {
  const [time, setTime] = useState(first);
  const [playing, setPlaying] = useState(false);
  const now = useRef(time);
  const go = useCallback((v: number) => {
    now.current = v;
    setTime(v);
  }, []);
  useEffect(() => {
    if (!playing) return;
    let [frame, last] = [0, performance.now()];
    const step = (t: number) => {
      const next = Math.min(end, now.current + (Math.min(100, t - last) / 1000) * rate);
      last = t;
      go(next);
      if (next >= end) setPlaying(false);
      else frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [playing, end, rate, go]);
  return {
    time,
    playing,
    /** Chosen by hand: it stops there. */
    choose: useCallback(
      (v: number) => {
        setPlaying(false);
        go(Math.min(end, Math.max(0, v)));
      },
      [end, go],
    ),
    toggle: () => {
      if (!playing && now.current >= end) go(0);
      setPlaying(!playing);
    },
    start: (from: number) => {
      go(from);
      setPlaying(true);
    },
  };
}
