import { useState } from 'react';
import { ShieldCheck, LayoutGrid, BatteryCharging, Activity, TriangleAlert, History } from 'lucide-react';
import { useGuardian, api } from './useGuardian.js';
import { Chain, Stats, readings, Insight, Security, Telemetry, Records } from './views.jsx';
import { scenarios } from './data/demoTelemetry.js';
import { getStatus } from './utils/status.js';

const pages = [['Overview', LayoutGrid], ['Charging', BatteryCharging], ['Security', ShieldCheck], ['Telemetry', Activity], ['Faults', TriangleAlert], ['Sessions', History]];
const sim = ['NORMAL', 'THERMAL_RISE', 'CURRENT_SPIKE', 'DOOR_OPEN', 'GUN_REMOVED', 'E_STOP', 'SENSOR_DROPOUT'];

export default function App() {
  const [page, setPage] = useState('Overview');
  const [demo, setDemo] = useState('');
  const [scenario, setScenario] = useState('');
  const [error, setError] = useState('');
  const g = useGuardian(demo);
  const status = g.fresh ? getStatus(g.t) : { label: 'Status unknown', tone: 'idle', note: `${g.link}. Readings are hidden until fresh data arrives.` };
  const run = (name) => {
    setError('');
    api('/api/mock/scenario', { scenario: name }).then(() => setScenario(name)).catch((e) => setError(e.message));
  };
  return (
    <div className="shell">
      <aside>
        <div className="brand"><ShieldCheck size={24} aria-hidden="true" />Smart Guardian</div>
        <nav aria-label="Main">
          {pages.map(([name, Icon]) => (
            <button key={name} aria-current={page === name ? 'page' : undefined} onClick={() => setPage(name)}><Icon size={18} aria-hidden="true" />{name}</button>
          ))}
        </nav>
      </aside>
      <main>
        <header>
          <div>
            <h1>{page}</h1>
            <p className="muted">{g.link}{g.source === 'simulator' ? ' · Simulated data from the backend' : g.source === 'demo' ? ' · Simulated values' : g.source === 'hardware' ? ' · ESP32 hardware' : ''}</p>
          </div>
          <div className="row">
            {!demo && g.source === 'simulator' && (
              <label>Simulator <select value={scenario} onChange={(e) => run(e.target.value)}>
                <option value="" disabled>Choose scenario</option>{sim.map((s) => <option key={s} value={s}>{s.replaceAll('_', ' ').toLowerCase()}</option>)}
              </select></label>
            )}
            <label>Offline demo <select value={demo} onChange={(e) => setDemo(e.target.value)}>
              <option value="">Off</option>{Object.keys(scenarios).map((s) => <option key={s}>{s}</option>)}
            </select></label>
          </div>
        </header>
        {error && <p className="alert" role="alert">{error}</p>}
        <div className={`status ${status.tone}`} role="status"><strong>{status.label}</strong><span>{status.note}</span></div>
        {page === 'Overview' && <><section className="panel"><h2>Protection chain</h2><Chain g={g} /></section><Stats items={readings(g)} /><Insight g={g} /></>}
        {page === 'Charging' && <><Stats items={readings(g)} /><Insight g={g} /><Records kind="sessions" demo={demo} /></>}
        {page === 'Security' && <Security g={g} />}
        {page === 'Telemetry' && <Telemetry g={g} />}
        {page === 'Faults' && <Records key="f" kind="faults" demo={demo} />}
        {page === 'Sessions' && <Records key="s" kind="sessions" demo={demo} />}
      </main>
    </div>
  );
}
