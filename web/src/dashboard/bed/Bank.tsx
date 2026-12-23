// The bank of the Mura, cut open: the water sinks in it, a person stands where it once reached. Only the water is measured.
import { useEffect, useRef, useState } from 'react';

import bank from './bank.webp';
import css from './bed.module.css';
import { CM, face, FAR, H, heightOf, shore, surface, THEN, under, W } from './geometry';

/** Goes to a new height within half a second, or at once for who wants no motion. */
function useGlide(to: number, still: boolean): number {
  const [at, setAt] = useState(to);
  const now = useRef(to);
  useEffect(() => {
    if (still) {
      now.current = to;
      return;
    }
    const [from, begun] = [now.current, performance.now()];
    let frame = requestAnimationFrame(function step(time) {
      const f = Math.min(1, Math.max(0, (time - begun) / 500));
      now.current = from + (to - from) * (1 - (1 - f) ** 3);
      setAt(now.current);
      if (f < 1) frame = requestAnimationFrame(step);
    });
    return () => cancelAnimationFrame(frame);
  }, [to, still]);
  return still ? to : at;
}

const STAFF = 392; // where the gauge staff stands
const RIPPLES = Array.from({ length: 26 }, (_, i) => ({ x: ((i * 379) % 1000) / 1000, k: 0.05 + 0.9 * (((i * 137) % 100) / 100) ** 1.5, long: 26 + ((i * 53) % 60) }));

/** 175 cm tall, seen from behind, looking over the river. */
const Person = () => (
  <g transform={`translate(${shore(THEN) + 24} ${THEN - 5}) scale(${CM})`}>
    <ellipse cx="6" cy="1" rx="34" ry="5" fill="rgb(30 30 26 / 0.35)" />
    <path d="M-15 -4h13l1 4h-19q0 -4 5 -4ZM3 -4h13q5 0 5 4h-19Z" fill="#3a2c22" />
    <path d="M-16 -86Q-18 -44 -14 -4H-2L1 -72L4 -4H16Q19 -46 16 -86Z" fill="#3b4c63" />
    <path d="M1 -80L4 -4H16Q19 -46 16 -86Z" fill="#334257" />
    <path d="M-19 -140Q-26 -138 -28 -122L-31 -88Q-32 -78 -27 -76Q-23 -77 -22 -86L-17 -116ZM19 -140Q26 -138 28 -122L31 -88Q32 -78 27 -76Q23 -77 22 -86L17 -116Z" fill="#b5452f" />
    <path d="M-31 -82q-1 9 3 10t6 -8ZM31 -82q1 9 -3 10t-6 -8Z" fill="#d9a583" />
    <path d="M-7 -146Q-20 -143 -20 -134L-18 -82Q0 -78 18 -82L20 -134Q20 -143 7 -146Z" fill="#cf5238" />
    <path d="M4 -145Q18 -143 20 -134L18 -82Q10 -80 5 -80Z" fill="#b5452f" />
    <path d="M-5 -152h10v8q-5 4 -10 0Z" fill="#c99373" />
    <ellipse cx="0" cy="-160" rx="9.500" ry="12" fill="#d9a583" />
    <path d="M-10.500 -157Q-12 -175 0 -175Q12 -175 10.500 -157Q8 -150 0 -150Q-8 -150 -10.500 -157Z" fill="#4a3526" />
  </g>
);

export function Bank({ then, level, still, width, height, narrow, words }: {
  /** The level in the first period, which stands always at the same place, and the one shown now. */
  then: number;
  level: number;
  still: boolean;
  width: number;
  height: number;
  narrow: boolean;
  words: { then: string; now: string | null; change: string | null; drawn: string; person: string; label: string };
}) {
  const y = useGlide(heightOf(level, then), still);
  // on a telephone only the part around the water's edge
  const [left, wide] = narrow ? [252, (H * width) / height] : [0, (H * width) / height];
  const px = H / height; // so that the words keep their size
  const size = (narrow ? 12.5 : 14) * px;
  const x = shore(y);
  const low = Math.ceil((then - (H - THEN) / CM) / 10) * 10;
  const marks = Array.from({ length: 40 }, (_, i) => low + i * 10).filter((v) => heightOf(v, then) > 116 && heightOf(v, then) < 424);
  const at = STAFF + 78; // where the arrow stands, or its words
  const apart = y - THEN;
  return (
    <svg className={css.bank} width={width} height={height} viewBox={`${left} 0 ${wide} ${H}`} role="img" aria-label={words.label} data-y={y.toFixed(1)}>
      <defs>
        <linearGradient id="mura-top" gradientUnits="userSpaceOnUse" x1="0" x2="0" y1={FAR[1]} y2={y}>
          <stop offset="0" stopColor="#b9cbc9" />
          <stop offset="0.12" stopColor="#7f9a8e" />
          <stop offset="0.45" stopColor="#6d8f8a" />
          <stop offset="1" stopColor="#527a78" />
        </linearGradient>
        <linearGradient id="mura-face" gradientUnits="userSpaceOnUse" x1="0" x2="0" y1={y} y2={H}>
          <stop offset="0" stopColor="#4f8583" stopOpacity="0.62" />
          <stop offset="1" stopColor="#1f4348" stopOpacity="0.86" />
        </linearGradient>
        <clipPath id="mura-river">
          <path d={surface(y)} />
        </clipPath>
      </defs>
      <image href={bank} x="0" y="0" width={W} height={H} preserveAspectRatio="none" />
      <path d={under} fill="#54706a" />
      <path d={surface(y)} fill="url(#mura-top)" />
      <g clipPath="url(#mura-river)" className={css.ripples}>
        {RIPPLES.map((r, i) => {
          const [ry, k] = [FAR[1] + (y - FAR[1]) * r.k, r.k];
          const rx = -40 + r.x * (shore(y) + 40) * 1.05;
          return <path key={i} d={`M${rx} ${ry}q${(r.long * k) / 2} ${-3 * k} ${r.long * k} 0t${r.long * k} 0`} strokeWidth={0.6 + 1.5 * k} />;
        })}
      </g>
      <path d={face(y)} fill="url(#mura-face)" />
      <path d={`M-60 ${y}H${x}`} stroke="#e4f3f1" strokeWidth="2.400" />
      <g className={css.staff} style={{ fontSize: 12.5 }}>
        <rect x={STAFF - 17} y="112" width="34" height="316" rx="2" fill="#fbfaf4" />
        {marks.map((v) => (
          <g key={v}>
            <rect x={STAFF - 17} y={heightOf(v, then) - 0.8} width={v % 50 === 0 ? 34 : 10} height="1.600" fill="#17303f" />
            {v % 50 === 0 && (
              <text x={STAFF + 15} y={heightOf(v, then) - 4} textAnchor="end">
                {v}
              </text>
            )}
          </g>
        ))}
        {y < 428 && <rect x={STAFF - 17} y={y} width="34" height={428 - y} fill="#2f6467" opacity="0.5" />}
      </g>
      <path d={`M${STAFF + 17} ${THEN}H${shore(THEN) + 4}`} className={css.once} />
      <Person />
      <g className={css.sign} style={{ fontSize: size }}>
        <text x={narrow ? STAFF + 26 : at + 6} y={THEN - 8 * px}>{words.then}</text>
        {words.change && Math.abs(apart) > 30 && (
          <>
            <path d={`M${at - 24} ${THEN + 3}V${y - 4}m-5 ${apart > 0 ? -8 : 8}l5 ${apart > 0 ? 8 : -8}l5 ${apart > 0 ? -8 : 8}`} className={css.arrow} />
            <text x={at - 14} y={(THEN + y) / 2 + size * 0.35} fontSize={size * 1.35} className={css.change}>{words.change}</text>
          </>
        )}
        {words.now && <text x={STAFF + 24} y={y + size * 1.35}>{words.now}</text>}
      </g>
      <text x={narrow ? left + wide - 10 * px : 1180} y={H - 16 * px} textAnchor="end" className={css.drawn} style={{ fontSize: size * 1.08 }}>
        {words.drawn}
      </text>
      <text x={shore(THEN) + 72} y={THEN + 6} className={css.small} style={{ fontSize: size * 0.95 }}>
        {words.person}
      </text>
    </svg>
  );
}
