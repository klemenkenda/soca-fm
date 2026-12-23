// The landscape behind the dots: an illustration of the fields at Rateče, painted from a photograph
// (scripts/build_radiation_scene.py), with the light of the hour, clouds and snow. All of it glides.
import { clamp, daylight, INSTRUMENT, sunAt, type Air } from './air';
import css from './radiation.module.css';
import summer from './summer.webp';
import winter from './winter.webp';

const CLOUDS = [
  [90, 70, 210, 46], [260, 40, 260, 50], [480, 86, 250, 44], [660, 46, 300, 56], [860, 92, 260, 42], [1040, 54, 250, 52], [380, 128, 230, 30], [760, 138, 240, 30], [1000, 146, 230, 28],
] as const;

export function Backdrop({ air }: { air: Air }) {
  const day = daylight(air.time);
  const grey = Math.max(1 - air.clear, Math.min(1, air.rain / 6));
  const { height, way } = sunAt(air.time);
  const low = day * (1 - clamp(Math.abs(height) * 5));
  return (
    <div className={css.backdrop}>
      <div className={css.sky} />
      <div className={css.night} style={{ opacity: 1 - day }} />
      <div className={css.dusk} style={{ opacity: low * (1 - 0.7 * grey) }} />
      <div className={css.sun} style={{ opacity: day * (1 - grey), transform: `translate(${(way * 100).toFixed(1)}cqw, ${(52 - 58 * height).toFixed(1)}cqh)` }} />
      <div className={css.overcast} style={{ opacity: 0.9 * grey * day }} />
      <svg className={css.clouds} style={{ opacity: 0.25 + 0.75 * grey }} viewBox="0 0 1200 300" preserveAspectRatio="none">
        {CLOUDS.map(([x, y, rx, ry], i) => (
          <ellipse key={i} cx={x} cy={y} rx={rx * (0.35 + 0.75 * grey)} ry={ry * (0.35 + 1.15 * grey)} />
        ))}
      </svg>
      <img src={summer} alt="" />
      <img src={winter} alt="" style={{ opacity: clamp(air.snow / 12) }} />
      <div className={css.soil} style={{ top: `${INSTRUMENT.y * 100}%` }} />
      <div className={css.gloom} style={{ opacity: 0.3 * grey * day }} />
      <div className={css.shade} style={{ opacity: 0.74 * (1 - day) }} />
    </div>
  );
}
