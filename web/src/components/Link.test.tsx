// Where links lead: as they are written on the pages of the site, and to the own pages of a place within it.
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useEffect, useRef } from 'react';
import { MemoryRouter, useLocation } from 'react-router';

import { leads, Link, NavLink, useDrawnLink, useGo, Within, type Place } from './Link';

const PLACE: Place = { root: '/org/example', paths: ['', 'entities/:id', 'events', 'map'], closed: ['catalogue', 'catalogue/sources/:name'] };

test('a link leads to the page of the place, where it has one', () => {
  expect(leads(PLACE, '/entities/5')).toBe('/org/example/entities/5');
  expect(leads(PLACE, '/map?place=5#here')).toBe('/org/example/map?place=5#here');
  expect(leads(PLACE, '/')).toBe('/org/example');
  expect(leads(PLACE, '/?days=3')).toBe('/org/example?days=3');
  expect(leads(PLACE, { pathname: '/entities/5', search: '?a=1' })).toEqual({ pathname: '/org/example/entities/5', search: '?a=1' });
});

test('the others stay: pages it does not have, its own addresses, relative ones and other sites', () => {
  for (const to of ['/series/5', '/entities/5/more', '/org/example/events', '?page=2', 'events', '//elsewhere.example/map', 'https://elsewhere.example/map']) expect(leads(PLACE, to)).toBe(to);
  expect(leads(null, '/entities/5')).toBe('/entities/5');
  expect(leads(null, '/catalogue')).toBe('/catalogue');
});

function Links() {
  const go = useGo();
  return (
    <>
      <Link to="/entities/5">Bridge</Link>
      <Link to="/catalogue/sources/example">Source</Link>
      <NavLink to="/catalogue">Catalogue</NavLink>
      <NavLink to="/events">Events</NavLink>
      <button type="button" onClick={() => void go('/entities/7')}>
        Go
      </button>
      <output>{useLocation().pathname}</output>
    </>
  );
}

function Drawn() {
  const box = useRef<HTMLDivElement>(null);
  const link = useDrawnLink();
  useEffect(() => {
    box.current!.replaceChildren(link('/entities/5', '<b>Bridge</b>'), link('/series/5', 'Series'));
  }, [link]);
  return (
    <>
      <div ref={box} />
      <output>{useLocation().pathname}</output>
    </>
  );
}

test('words drawn outside React are a link only where the place has the page, and never markup', async () => {
  const inside = render(<MemoryRouter><Within {...PLACE}><Drawn /></Within></MemoryRouter>); // prettier-ignore
  const links = screen.getAllByRole('link');
  expect(links.map((l) => [l.textContent, l.getAttribute('href')])).toEqual([['<b>Bridge</b>', '/org/example/entities/5']]);
  await userEvent.click(links[0]!);
  expect(screen.getByRole('status')).toHaveTextContent('/org/example/entities/5');
  inside.unmount();
  render(<MemoryRouter><Drawn /></MemoryRouter>); // prettier-ignore
  expect(screen.queryByRole('link')).toBeNull();
  expect(screen.getByText('<b>Bridge</b>Series')).toBeVisible();
});

test('within a place its links, its navigation and what a click opens stay there; a closed page is words alone', async () => {
  const inside = render(<MemoryRouter><Within {...PLACE}><Links /></Within></MemoryRouter>); // prettier-ignore
  expect(screen.getAllByRole('link').map((l) => [l.textContent, l.getAttribute('href')])).toEqual([['Bridge', '/org/example/entities/5'], ['Events', '/org/example/events']]);
  expect(screen.getByText('Source')).toBeVisible();
  expect(screen.queryByText('Catalogue')).toBeNull();
  await userEvent.click(screen.getByRole('button'));
  expect(screen.getByRole('status')).toHaveTextContent('/org/example/entities/7');
  inside.unmount();
  render(<MemoryRouter><Links /></MemoryRouter>); // prettier-ignore
  expect(screen.getAllByRole('link').map((l) => l.getAttribute('href'))).toEqual(['/entities/5', '/catalogue/sources/example', '/catalogue', '/events']);
  await userEvent.click(screen.getByRole('button'));
  expect(screen.getByRole('status')).toHaveTextContent('/entities/7');
});
