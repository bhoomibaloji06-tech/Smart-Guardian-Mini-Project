import { useEffect, useState } from 'react';
import { scenarios } from './data/demoTelemetry.js';

export const API = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';
const WS = import.meta.env.VITE_WS_URL || 'ws://localhost:8000/ws/telemetry';

export async function api(path, body) {
  const res = await fetch(API + path, body && { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const json = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof json.detail === 'string' ? json.detail : `Request failed (${res.status})`);
  return json;
}

export function useGuardian(demo) {
  const [live, setLive] = useState({ t: null, ml: {}, history: [], at: 0, open: false, hardware: null });
  const [now, setNow] = useState(Date.now());
  const [source, setSource] = useState('unknown');
  useEffect(() => { const id = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(id); }, []);
  useEffect(() => {
    if (demo) return;
    let ws, timer, delay = 1000, stopped = false;
    const connect = () => {
      ws = new WebSocket(WS);
      ws.onopen = () => {
        delay = 1000;
        setLive((s) => ({ ...s, open: true }));
        // An invalid scenario changes nothing; the error text reveals simulator or hardware mode.
        api('/api/mock/scenario', { scenario: 'PROBE' }).catch((e) => setSource(e.message.includes('disabled') ? 'hardware' : 'simulator'));
      };
      ws.onmessage = (e) => {
        try {
          const m = JSON.parse(e.data);
          const t = m.telemetry;
          if (!t || typeof t.temp !== 'number') return;
          const at = Date.now();
          const point = { time: new Date(at).toLocaleTimeString([], { hour12: false }), Voltage: t.volt, Current: t.curr, Power: t.pwr / 1000, Energy: t.energy * 1000, Temperature: t.temp };
          setLive((s) => ({ t, ml: m.ml_prediction || {}, at, open: true, hardware: m.connection?.hardware, history: [...s.history.slice(-119), point] }));
        } catch { /* ignore malformed messages */ }
      };
      ws.onclose = () => {
        if (stopped) return;
        setLive((s) => ({ ...s, open: false }));
        timer = setTimeout(connect, delay);
        delay = Math.min(delay * 2, 15000);
      };
    };
    connect();
    return () => { stopped = true; clearTimeout(timer); ws.close(); };
  }, [demo]);

  if (demo) return { t: scenarios[demo], ml: {}, history: [], fresh: true, link: 'Offline demo', source: 'demo' };
  const fresh = live.open && now - live.at < 4000 && live.hardware !== 'unavailable';
  const link = !live.open ? 'Backend offline' : fresh ? 'Connected' : 'No fresh telemetry';
  return { ...live, fresh, link, source };
}
