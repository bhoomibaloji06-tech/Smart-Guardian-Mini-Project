import { DoorClosed, DoorOpen, Plug, Lock, OctagonX } from 'lucide-react';

export default function Interlocks({ t }) {
  const rows = [
    [t.door ? DoorClosed : DoorOpen, 'Cabinet door', t.door ? 'Closed' : 'Open', t.door ? 'good' : 'warn'],
    [Plug, 'Charging gun', t.plug ? 'Docked' : 'Removed', t.plug ? 'good' : 'warn'],
    [Lock, 'Servo lock', 'Unavailable', 'idle'],
  ];
  return (
    <section className="panel safety">
      <h2>Interlocks</h2>
      <ul>
        {rows.map(([Icon, name, state, tone]) => (
          <li key={name}><Icon size={18} aria-hidden="true" />{name}<b className={tone}>{state}</b></li>
        ))}
      </ul>
      <button className="estop" disabled><OctagonX size={18} aria-hidden="true" />Emergency stop</button>
      <p>Remote stop is not connected. Use the physical stop on the charger.</p>
    </section>
  );
}
