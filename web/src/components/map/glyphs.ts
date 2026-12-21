// Pictograms of the types of entities, drawn white on a badge of the group's colour: on the map's
// canvas and in the list beside it, from the same paths. Where the national topographic map (DTK 50)
// has a sign it is followed (a bridge's brackets, a dam's wall, a spring, P for parking); elsewhere
// the sign that is usual on maps of the web.
//
// Paths are in a box of 24 by 24 with its centre at 12,12 and stay within 4..20. A part is stroked
// (2 units wide, round ends) unless it is to be filled.

export interface GlyphPart {
  d: string;
  fill?: boolean;
  /** a stroke of another width than 2 */
  width?: number;
}

const DROP = 'M12 4.5c2.6 3.2 5 6 5 9a5 5 0 0 1-10 0c0-3 2.4-5.8 5-9Z';
const WAVES = 'M5 9c1.2-1 2.3-1 3.5 0s2.3 1 3.5 0 2.3-1 3.5 0 2.3 1 3.5 0M5 13.5c1.2-1 2.3-1 3.5 0s2.3 1 3.5 0 2.3-1 3.5 0 2.3 1 3.5 0';

export const GLYPHS: Record<string, GlyphPart[]> = {
  // rescue
  fire_station: [{ d: 'M12 3.8c1.2 3.2 5.2 5.2 5.2 9.7a5.2 5.2 0 0 1-10.4 0c0-2.2 1.1-3.8 2.6-4.8-.2 2 .9 3.1 2.1 3.3-.9-2.6-.6-5.4.5-8.2Z', fill: true }],
  police_station: [{ d: 'M12 4l7 2.6v5c0 4.1-3 7-7 8.6-4-1.6-7-4.5-7-8.6v-5Z', fill: true }],
  civil_protection_unit: [{ d: 'M12 5l7.5 13h-15Z', fill: true }],
  shelter: [{ d: 'M4.5 12.5 12 6l7.5 6.5M7 11v7.5h10V11' }],
  siren: [
    { d: 'M5 10h3l5.5-4v12L8 14H5Z', fill: true },
    { d: 'M16 9.5a3.5 3.5 0 0 1 0 5M18.3 7.3a6.6 6.6 0 0 1 0 9.4', width: 1.6 },
  ],
  // health
  hospital: [{ d: 'M8 6v12M16 6v12M8 12h8', width: 2.8 }],
  health_centre: [{ d: 'M12 5.5v13M5.5 12h13', width: 3.6 }],
  pharmacy: [{ d: 'M7.8 16.2a3 3 0 0 1 0-4.2l4.2-4.2a3 3 0 0 1 4.2 4.2L12 16.2a3 3 0 0 1-4.2 0ZM9.9 9.9l4.2 4.2' }],
  care_home: [
    { d: 'M4.5 12 12 5.5l7.5 6.5M7 10.5V18.5h10v-8' },
    { d: 'M12 16.6l-2.3-2.2a1.4 1.4 0 0 1 2.3-1.5 1.4 1.4 0 0 1 2.3 1.5Z', fill: true },
  ],
  // energy
  power_plant: [{ d: 'M13.2 3.8 6.5 13.2H11l-1 7 6.6-9.3h-4.5Z', fill: true }],
  substation: [{ d: 'M6 12a3.5 3.5 0 1 0 7 0 3.5 3.5 0 1 0-7 0M11 12a3.5 3.5 0 1 0 7 0 3.5 3.5 0 1 0-7 0', width: 1.8 }],
  gas_point: [{ d: 'M4.5 9v6M19.5 9v6M4.5 12h15M12 12V7.5M9 7.5h6' }],
  fuel_depot: [
    { d: 'M6 8v8c0 1.4 2.7 2.5 6 2.5s6-1.1 6-2.5V8M6 8c0 1.4 2.7 2.5 6 2.5S18 9.4 18 8s-2.7-2.5-6-2.5S6 6.6 6 8Z', width: 1.8 },
  ],
  // water
  dam: [
    { d: 'M10.5 4.5h3L16 19.5h-5.5Z', fill: true },
    { d: 'M4.5 8.5c.9-.8 1.8-.8 2.7 0s1.8.8 2.7 0M4.5 12.5c.9-.8 1.8-.8 2.7 0s1.8.8 2.7 0', width: 1.6 },
    { d: 'M16.5 17h3', width: 1.6 },
  ],
  wastewater_plant: [{ d: DROP, width: 1.8 }, { d: 'M5.5 18.5 18.5 5.5', width: 1.8 }],
  water_source: [{ d: 'M10 7.5a3 3 0 1 0 0 6 3 3 0 1 0 0-6Z', fill: true }, { d: 'M12.3 12.6c2.2 1.6 3.6 3.6 4.7 6.4' }],
  water_treatment: [{ d: DROP, width: 1.8 }, { d: 'M9.7 14.2l1.7 1.7 3-3.3', width: 1.8 }],
  reservoir: [{ d: WAVES }, { d: 'M5 17.5h14' }],
  water_body: [{ d: WAVES }],
  flood_defence: [{ d: 'M4 18h16M7 18l2.2-6.5h5.6L17 18' }, { d: 'M4.5 8c1.2-1 2.3-1 3.5 0s2.3 1 3.5 0', width: 1.6 }],
  // transport
  bridge: [{ d: 'M5.5 6.5l3 2.5v6l-3 2.5M18.5 6.5l-3 2.5v6l3 2.5', width: 2.2 }],
  tunnel: [{ d: 'M5 19v-6a7 7 0 0 1 14 0v6M9 19v-5a3 3 0 0 1 6 0v5' }],
  airport: [
    {
      d: 'M12 3.5c.8 0 1.3.7 1.3 1.5v4.6l6.2 3.7v2l-6.2-1.9v3.6l1.9 1.4v1.6L12 19.1l-3.2.9v-1.6l1.9-1.4v-3.6l-6.2 1.9v-2l6.2-3.7V5c0-.8.5-1.5 1.3-1.5Z',
      fill: true,
    },
  ],
  port: [{ d: 'M12 7.5V19M8.5 10.5h7M6 14a6 6 0 0 0 12 0M12 4a1.75 1.75 0 1 0 0 3.5 1.75 1.75 0 1 0 0-3.5Z', width: 1.8 }],
  fuel_station: [
    { d: 'M6.5 5.5h7v13.5h-7Z', fill: true },
    { d: 'M13.5 10h2l1.5 1.5V16a1 1 0 0 0 2 0V9l-2-2', width: 1.6 },
    { d: 'M5 19.5h10', width: 1.6 },
  ],
  charging_site: [{ d: 'M9 4.5v4M15 4.5v4M6.5 8.5h11V11a5.5 5.5 0 0 1-11 0ZM12 16.5v3.5' }],
  car_park: [{ d: 'M8.5 19V5h4.5a4 4 0 0 1 0 8H8.5', width: 2.8 }],
  border_crossing: [{ d: 'M4.5 10h15v3.5h-15ZM6.5 13.5V19M17.5 13.5V19M9.5 10v3.5M14.5 10v3.5', width: 1.6 }],
  railway_station: [
    { d: 'M7.5 14.5V7a2 2 0 0 1 2-2h5a2 2 0 0 1 2 2v7.5a1.5 1.5 0 0 1-1.5 1.5h-6a1.5 1.5 0 0 1-1.5-1.5ZM7.5 11h9M9.5 19.5l1.2-3.5M14.5 19.5l-1.2-3.5', width: 1.7 },
  ],
  road_junction: [{ d: 'M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 1 0 0-7ZM12 4v4.5M12 15.5V20M4 12h4.5M15.5 12H20', width: 1.8 }],
  // public
  school: [{ d: 'M12 5.5 3.5 9.8 12 14l8.5-4.2Z', fill: true }, { d: 'M7 12v4c1.5 1.4 3.2 2 5 2s3.5-.6 5-2v-4M20 10v5', width: 1.7 }],
  kindergarten: [{ d: 'M12 5.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 1 0 0-13ZM9.2 13.4a3.4 3.4 0 0 0 5.6 0', width: 1.8 }],
  public_building: [{ d: 'M4.5 9.5 12 5l7.5 4.5Z', fill: true }, { d: 'M6.5 11v6M10 11v6M14 11v6M17.5 11v6M4.5 18.5h15', width: 1.7 }],
  telecom_site: [{ d: 'M12 9.5V19.5M9 19.5l3-10 3 10M8.6 7.2a4.8 4.8 0 0 1 6.8 0M6.4 5a8 8 0 0 1 11.2 0', width: 1.7 }],
  // measuring
  monitoring_station: [{ d: 'M5 15.5a7 7 0 0 1 14 0M12 15.5l3.5-4.5M5 18.5h14', width: 1.8 }],
  traffic_counter: [{ d: 'M5.5 14.5 7.2 9.5h9.6l1.7 5v3h-13ZM5.5 14.5h13M8 17.5V19M16 17.5V19', width: 1.7 }],
  grid_point: [{ d: 'M8.5 5v14M15.5 5v14M5 8.5h14M5 15.5h14', width: 1.4 }],
  smart_meter: [{ d: 'M6 5.5h12v13H6Z', width: 1.7 }, { d: 'M12.8 8 10 12.5h3.2L11.5 16', width: 1.7 }],
  street_light: [{ d: 'M9 19.5h6M12 19.5V9c0-2.2 1.5-3.5 3.5-3.5h1.5M15.5 5.5v3', width: 1.8 }],
};

export const glyphOf = (type: string): GlyphPart[] | undefined => GLYPHS[type];

/** Below this radius of its badge a pictogram cannot be read: the badge is drawn alone. */
export const GLYPH_FROM = 5.5;

/** The badge around a pictogram is this much larger than the radius of a plain symbol. */
export const BADGE = 1.3;

const paths = new Map<string, Path2D>();
function pathOf(d: string): Path2D {
  let p = paths.get(d);
  if (!p) paths.set(d, (p = new Path2D(d)));
  return p;
}

/** Draws a pictogram's badge at a place: `r` is the badge's radius. */
export function drawGlyph(
  ctx: CanvasRenderingContext2D,
  parts: GlyphPart[],
  x: number,
  y: number,
  r: number,
  o: { colour: string; ink: string; edge: string; edgeWidth: number },
) {
  ctx.beginPath();
  ctx.arc(x, y, r, 0, 2 * Math.PI);
  ctx.fillStyle = o.colour;
  ctx.fill();
  ctx.strokeStyle = o.edge;
  ctx.lineWidth = o.edgeWidth;
  ctx.stroke();
  if (r < GLYPH_FROM || typeof Path2D === 'undefined') return;
  const k = (1.62 * r) / 16; // the pictogram's 16 units (4..20) fill most of the badge
  ctx.save();
  ctx.translate(x - 12 * k, y - 12 * k);
  ctx.scale(k, k);
  ctx.fillStyle = ctx.strokeStyle = o.ink;
  ctx.lineCap = ctx.lineJoin = 'round';
  for (const part of parts) {
    const p = pathOf(part.d);
    if (part.fill) ctx.fill(p);
    else {
      ctx.lineWidth = part.width ?? 2;
      ctx.stroke(p);
    }
  }
  ctx.restore();
}
