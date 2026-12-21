import { useEffect, useState } from 'react';
import { DoorClosed, Plug, Thermometer, Zap, OctagonX, Lock, Car } from 'lucide-react';
import { LineChart, Line, XAxis, YAxis, Tooltip, ReferenceLine, ResponsiveContainer } from 'recharts';
import { api } from './useGuardian.js';
import { toWatts, toWattHours } from './utils/formatters.js';

const lockText = (t) => (t?.servoLock == null ? 'Unavailable' : t.servoLock ? 'Engaged' : 'Released');

// The conditions that must all hold before energy reaches the vehicle.
export function Chain({ g }) {
  const t = g.fresh ? g.t : null;
  const links = [
    [DoorClosed, 'Cabinet door', t && (t.door ? 'Closed' : 'Open'), t?.door],
    [Plug, 'Charging gun', t && (t.plug ? 'Docked' : 'Removed'), t?.plug],
    [Thermometer, 'Temperature', t && `${t.temp.toFixed(1)} °C`, t && !t.overTemp && t.temp < 38],
    [Zap, 'Current', t && `${t.curr.toFixed(0)} mA`, t && !t.overCurrent && t.curr < 800],
    [OctagonX, 'Emergency stop', t && (t.eStop ? 'Active' : 'Clear'), t && !t.eStop],
  ];
  let flowing = !!t;
  return (
    <ol className="chain">
      {links.map(([Icon, name, value, ok]) => {
        flowing = flowing && ok;
        return (
          <li key={name} className={`${!t ? '' : ok ? 'ok' : 'broken'} ${flowing ? 'flow' : ''}`}>
            <span><Icon size={22} aria-hidden="true" /></span><b>{name}</b><small>{value || 'Unknown'}</small>
          </li>
        );
      })}
      <li className={flowing && t.charging ? 'ok flow' : ''}>
        <span><Car size={22} aria-hidden="true" /></span><b>Vehicle</b><small>{!t ? 'Unknown' : t.charging ? 'Charging' : 'Not charging'}</small>
      </li>
    </ol>
  );
}

export function Stats({ items }) {
  return <dl className="stats">{items.map(([name, value, unit]) => <div key={name}><dt>{name}</dt><dd>{value} <small>{unit}</small></dd></div>)}</dl>;
}

export const readings = (g) => {
  const t = g.fresh ? g.t : null;
  return [['Power', t ? toWatts(t.pwr) : '–', 'W'], ['Voltage', t ? t.volt.toFixed(2) : '–', 'V'], ['Current', t ? t.curr.toFixed(1) : '–', 'mA'],
    ['Temperature', t ? t.temp.toFixed(1) : '–', '°C'], ['Energy meter', t ? toWattHours(t.energy) : '–', 'Wh']];
};

export function Insight({ g }) {
  const m = g.ml;
  const ready = g.fresh && m.ml_status && m.ml_status !== 'unavailable';
  return (
    <section className="panel">
      <h2>Predictive insight</h2>
      {ready ? (
        <>
          <Stats items={[['Anomaly score', Number(m.anomaly_score ?? 0).toFixed(2), ''], ['Thermal', m.thermal_warning ? 'Warning' : 'No warning', ''],
            ['Current', m.current_warning ? 'Warning' : 'No warning', ''], ['Time to full', m.estimated_time_to_full_min == null ? '–' : Math.round(m.estimated_time_to_full_min), 'min']]} />
          <p className="muted">ML estimate{m.ml_status === 'warming_up' ? ', still warming up' : ''}. Hardware cutoffs remain in charge.</p>
        </>
      ) : <p className="muted">ML estimates are unavailable.</p>}
    </section>
  );
}

export function Security({ g }) {
  const [ask, setAsk] = useState(null);
  const [msg, setMsg] = useState('');
  const [busy, setBusy] = useState(false);
  const active = g.t?.eStop;
  const send = async () => {
    const next = ask.next;
    setAsk(null); setBusy(true); setMsg('Waiting for confirmation…');
    try { await api('/api/estop', { active: next }); setMsg(`Backend verified: emergency stop ${next ? 'active' : 'released'}.`); }
    catch (e) { setMsg(`Not confirmed: ${e.message}. Check the charger itself.`); }
    setBusy(false);
  };
  return (
    <>
      <section className="panel"><h2>Protection chain</h2><Chain g={g} /></section>
      <div className="two">
        <section className="panel">
          <h2>Servo gun lock</h2>
          <p className="big"><Lock size={28} aria-hidden="true" />{g.fresh ? lockText(g.t) : 'Unknown'}</p>
          <p className="muted">Status only. The backend has no lock or unlock command.</p>
        </section>
        <section className="panel">
          <h2>Remote emergency stop</h2>
          {ask ? (
            <div role="alertdialog" aria-label="Confirm command">
              <p>{ask.next ? 'Stop charging now?' : 'Release the emergency stop? Check that the charger is safe first.'}</p>
              <button className="danger" onClick={send}>{ask.next ? 'Yes, stop charging' : 'Yes, release'}</button>
              <button className="plain" onClick={() => setAsk(null)}>Cancel</button>
            </div>
          ) : (
            <button className="danger" disabled={busy || !g.fresh || g.source === 'demo'} onClick={() => setAsk({ next: !active })}>
              <OctagonX size={18} aria-hidden="true" />{active ? 'Release emergency stop' : 'Emergency stop'}
            </button>
          )}
          <p className="muted" role="status">{msg || (g.fresh && g.source !== 'demo' ? 'This does not replace the physical stop.' : 'Needs a live connection. Use the physical stop.')}</p>
        </section>
      </div>
    </>
  );
}

const charts = [['Voltage', 'V'], ['Current', 'mA', 800], ['Power', 'W'], ['Temperature', '°C', 38], ['Energy', 'Wh']];
export function Telemetry({ g }) {
  if (g.history.length < 2) return <section className="panel empty">Charts appear once live telemetry arrives. The offline demo has no history.</section>;
  return (
    <div className="two">
      {charts.map(([key, unit, limit]) => (
        <section className="panel" key={key}>
          <h2>{key} <small className="muted">{unit}{limit ? `, cutoff ${limit}` : ''}</small></h2>
          <ResponsiveContainer width="100%" height={180}>
            <LineChart data={g.history}>
              <XAxis dataKey="time" stroke="#a79bbd" fontSize={11} minTickGap={50} />
              <YAxis stroke="#a79bbd" fontSize={11} width={45} domain={limit ? [0, (max) => Math.ceil(Math.max(max, limit) * 1.1)] : ['auto', 'auto']} />
              <Tooltip contentStyle={{ background: '#181127', border: '1px solid #2d2246' }} />
              {limit && <ReferenceLine y={limit} stroke="#ff5c67" strokeDasharray="4 4" />}
              <Line dataKey={key} stroke="#67e3f9" strokeWidth={2} dot={false} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        </section>
      ))}
    </div>
  );
}

const when = (v) => (v ? new Date(v).toLocaleString() : '–');
export function Records({ kind, demo }) {
  const [state, setState] = useState({ rows: null, error: '' });
  const [filter, setFilter] = useState('All');
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (demo) return;
    let on = true;
    const load = () => api(`/api/${kind}`).then((d) => on && setState({ rows: d[kind], error: '' })).catch((e) => on && setState((s) => ({ ...s, error: e.message })));
    load();
    const id = setInterval(load, 4000);
    return () => { on = false; clearInterval(id); };
  }, [kind, demo, tick]);
  if (demo) return <section className="panel empty">History comes from the backend. Turn off the offline demo to see it.</section>;
  const faults = kind === 'faults';
  const options = faults ? ['All', 'Active', 'Resolved'] : ['All', 'ACTIVE', 'COMPLETED'];
  const rows = (state.rows || []).filter((r) => filter === 'All' || (faults ? (r.resolved ? 'Resolved' : 'Active') : r.status) === filter);
  return (
    <section className="panel">
      <div className="row">
        <label>Show <select value={filter} onChange={(e) => setFilter(e.target.value)}>{options.map((o) => <option key={o}>{o}</option>)}</select></label>
        {state.error && <span role="alert">{state.error} <button className="plain" onClick={() => setTick(tick + 1)}>Retry</button></span>}
      </div>
      {!rows.length ? <p className="empty">{state.rows ? 'No records to show.' : state.error ? 'Records could not be loaded.' : 'Loading…'}</p> : (
        <div className="scroll"><table>
          <thead><tr>{(faults ? ['Time', 'Fault', 'Details', 'State'] : ['Start', 'End', 'Energy (Wh)', 'Est. cost', 'State']).map((h) => <th key={h}>{h}</th>)}</tr></thead>
          <tbody>{rows.map((r) => faults ? (
            <tr key={r.id}><td>{when(r.timestamp)}</td><td>{r.fault_type.replaceAll('_', ' ')}</td><td>{r.description}</td><td className={r.resolved ? '' : 'alert'}>{r.resolved ? 'Resolved' : 'Active'}</td></tr>
          ) : (
            <tr key={r.id}><td>{when(r.start_time)}</td><td>{when(r.end_time)}</td><td>{r.end_time ? r.total_wh.toFixed(3) : '–'}</td><td>{r.end_time ? r.estimated_cost.toFixed(4) : '–'}</td><td>{r.status}</td></tr>
          ))}</tbody>
        </table></div>
      )}
    </section>
  );
}
