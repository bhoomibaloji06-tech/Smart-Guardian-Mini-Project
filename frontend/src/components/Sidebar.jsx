import { LayoutGrid, Activity, History, TriangleAlert, Settings, Zap } from 'lucide-react';
const items = [['Overview', LayoutGrid], ['Telemetry', Activity], ['Sessions', History], ['Faults', TriangleAlert], ['Settings', Settings]];

export default function Sidebar() {
  return (
    <aside className="sidebar">
      <div className="brand"><Zap size={20} aria-hidden="true" /><span>Smart EV Charger</span></div>
      <nav aria-label="Main">
        {items.map(([name, Icon], i) => (
          <button key={name} disabled={i > 0} aria-current={i === 0 ? 'page' : undefined}>
            <Icon size={18} aria-hidden="true" />{name}{i > 0 && <small>Soon</small>}
          </button>
        ))}
      </nav>
    </aside>
  );
}
