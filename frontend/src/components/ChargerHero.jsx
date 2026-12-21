import { getStatus } from '../utils/status.js';
import { toWatts, toWattHours } from '../utils/formatters.js';

export default function ChargerHero({ t }) {
  const status = getStatus(t);
  return (
    <section className={`panel hero ${status.tone}`} aria-label="Charger status">
      <div className="ring">
        <svg viewBox="0 0 240 240" aria-hidden="true">
          <circle cx="120" cy="120" r="104" className="ring-track" />
          <circle cx="120" cy="120" r="104" className="ring-light" />
        </svg>
        <div className="ring-value"><strong>{toWatts(t.pwr)}</strong><span>watts</span></div>
      </div>
      <div className="hero-text" role="status">
        <h2>{status.label}</h2>
        <p>{status.note}</p>
        <dl>
          <dt>Energy this session</dt>
          <dd>{toWattHours(t.energy)} <small>Wh</small></dd>
        </dl>
      </div>
    </section>
  );
}
