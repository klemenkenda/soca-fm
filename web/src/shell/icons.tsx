// Line icons of the navigation and the menus: 20 px, drawn on a 24 px grid, colour from the text.
import type { ReactNode } from 'react';

const paths: Record<string, ReactNode> = {
  chat: (
    <>
      <path d="M12 4c5 0 8.5 3.2 8.5 7.3S17 18.6 12 18.6c-1 0-2-.1-2.9-.4L4.800 20.300l1.100-3.700C4.400 15.300 3.500 13.400 3.500 11.300 3.500 7.200 7 4 12 4Z" />
      <path d="M10 9.700c.1-1.200 1-1.900 2.100-1.900s2.100.7 2.100 1.800c0 1.600-2.100 1.600-2.100 3.100M12.100 15h.01" />
    </>
  ),
  send: <path d="M12 19V5M6 11l6-6 6 6" />,
  status: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <path d="m8 12.3 2.8 2.8 5.4-5.8" />
    </>
  ),
  forecast: (
    <>
      <path d="M3 15.5 8 9l4 4.5" />
      <path d="M12 13.5 21 6M12 13.5l9 4.5" strokeDasharray="2.5 2.8" />
    </>
  ),
  scenario: (
    <>
      <path d="M4 12h5M9 12c4 0 4-6 8-6h3M9 12c4 0 4 6 8 6h3" />
      <path d="m18 3.5 2.5 2.5L18 8.5M18 15.5l2.5 2.5-2.5 2.5" />
    </>
  ),
  situation: (
    <>
      <path d="M3 12h4l3-7 4 14 3-7h4" />
    </>
  ),
  catalogue: (
    <>
      <ellipse cx="12" cy="5.5" rx="7.5" ry="2.5" />
      <path d="M4.5 5.5v6.5c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5V5.5" />
      <path d="M4.5 12v6.5c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5V12" />
    </>
  ),
  ops: (
    <>
      <rect x="3.5" y="4" width="17" height="6" rx="1.5" />
      <rect x="3.5" y="14" width="17" height="6" rx="1.5" />
      <path d="M7 7h.01M7 17h.01M11 7h6M11 17h6" />
    </>
  ),
  org: (
    <>
      <path d="M3.5 9.5 12 4l8.5 5.500z" />
      <path d="M5.5 9.500V18M10 9.500V18M14 9.500V18M18.500 9.500V18M3.500 20h17" />
    </>
  ),
  map: (
    <>
      <path d="M9 4 3.5 6v14L9 18l6 2 5.5-2V4L15 6 9 4z" />
      <path d="M9 4v14M15 6v14" />
    </>
  ),
  objects: (
    <>
      <path d="M12 3.5 15.5 9.5h-7z" />
      <rect x="4" y="13.5" width="6.5" height="6.5" rx="1" />
      <circle cx="17" cy="16.8" r="3.4" />
    </>
  ),
  panel: (
    <>
      <rect x="3.5" y="4.5" width="17" height="15" rx="2" />
      <path d="M9.5 4.5v15" />
    </>
  ),
  expand: (
    <>
      <path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" />
    </>
  ),
  shrink: (
    <>
      <path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5" />
    </>
  ),
  collapse: (
    <>
      <path d="M11 17l-5-5 5-5M18 17l-5-5 5-5" />
    </>
  ),
  in: (
    <>
      <path d="M10 17l5-5-5-5M15 12H3M15 4h4a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-4" />
    </>
  ),
  pin: (
    <>
      <path d="M12 21s-6.5-5.8-6.5-11a6.5 6.5 0 0 1 13 0c0 5.2-6.5 11-6.5 11Z" />
      <circle cx="12" cy="10" r="2.3" />
    </>
  ),
  alert: (
    <>
      <path d="M12 3.5 2.8 19.5h18.4L12 3.5Z" />
      <path d="M12 10v4.2M12 16.8v.2" />
    </>
  ),
  dashboards: (
    <>
      <rect x="3.5" y="4" width="8" height="9" rx="1.5" />
      <rect x="14.5" y="4" width="6" height="5" rx="1.5" />
      <rect x="3.5" y="16" width="8" height="4" rx="1.5" />
      <rect x="14.5" y="12" width="6" height="8" rx="1.5" />
    </>
  ),
  menu: (
    <>
      <path d="M4 7h16M4 12h16M4 17h16" />
    </>
  ),
  chevron: <path d="m8 10 4 4 4-4" />,
  sun: (
    <>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2.5v2M12 19.5v2M4.6 4.6 6 6M18 18l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4 6 18M18 6l1.4-1.4" />
    </>
  ),
  moon: <path d="M20 14.5A8.5 8.5 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z" />,
  out: (
    <>
      <path d="M15 4h3.5A1.5 1.5 0 0 1 20 5.5v13a1.5 1.5 0 0 1-1.5 1.5H15" />
      <path d="M10 8 6 12l4 4M6 12h10" />
    </>
  ),
  live: (
    <>
      <circle cx="10.5" cy="10.5" r="6.5" />
      <path d="M15.5 15.5 20.5 20.500M10.5 7.500v3.500M10.5 13.500v.1" />
    </>
  ),
  board: (
    <>
      <rect x="3" y="4" width="18" height="12.5" rx="1.5" />
      <path d="M8.5 20.5h7M12 16.5v4M12 7.5l3 5.2H9z" />
    </>
  ),
  person: (
    <>
      <circle cx="12" cy="8" r="3.75" />
      <path d="M4.5 20c.6-3.9 3.6-6 7.5-6s6.9 2.1 7.5 6" />
    </>
  ),
  people: (
    <>
      <circle cx="9" cy="8.5" r="3.25" />
      <path d="M2.5 19.5c.5-3.5 3-5.5 6.5-5.5s6 2 6.5 5.5" />
      <path d="M15.5 5.5a3.25 3.25 0 0 1 0 6M18 14.5c2 .8 3.2 2.5 3.5 5" />
    </>
  ),
  wrench: <path d="M20 7.2a4.8 4.8 0 0 1-6.4 4.7L7 18.5a2 2 0 0 1-2.9-2.9l6.6-6.6A4.8 4.8 0 0 1 16.6 3.8L13.9 6.5l.6 3 3 .6L20 7.2Z" />,
  star: <path d="M11 4.5 13 10l5.5 2L13 14l-2 5.5L9 14l-5.5-2L9 10zM18.5 3.5v4M16.5 5.5h4" />,
  air: <path d="M3 8h11a3 3 0 1 0-3-3M3 12h15a3 3 0 1 1-3 3M3 16h7a2.5 2.5 0 1 1-2.5 2.5" />,
  river: <path d="M3 7c3-2.5 6 2.5 9 0s6 2.5 9 0M3 12.5c3-2.5 6 2.5 9 0s6 2.5 9 0M3 18c3-2.5 6 2.5 9 0s6 2.5 9 0" />,
  road: <path d="M7 4 3.5 20M17 4l3.5 16M12 5v2.5M12 11v2.5M12 17v2.5" />,
  shield: <path d="M12 3.5 19 6v5.5c0 4.3-2.9 7.5-7 9-4.1-1.5-7-4.7-7-9V6z" />,
  globe: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <path d="M3.5 12h17M12 3.5c2.5 2.6 3.5 5.4 3.5 8.5s-1 5.9-3.5 8.5c-2.5-2.6-3.5-5.4-3.5-8.5s1-5.9 3.5-8.5z" />
    </>
  ),
};

export function Icon({ name, size = 20 }: { name: string; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {paths[name] ?? paths.situation}
    </svg>
  );
}
