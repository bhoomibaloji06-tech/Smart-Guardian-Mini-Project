export default function Readings({ t }) {
  const rows = [
    { name: 'Voltage', value: t.volt.toFixed(2), unit: 'V' },
    { name: 'Current', value: t.curr.toFixed(1), unit: 'mA', raw: t.curr, limit: 800, fault: t.overCurrent },
    { name: 'Probe temperature', value: t.temp.toFixed(1), unit: '°C', raw: t.temp, limit: 38, fault: t.overTemp },
  ];
  return (
    <section className="panel readings" aria-label="Live readings">
      {rows.map((r) => (
        <div key={r.name}>
          <h3>{r.name}</h3>
          <p><strong>{r.value}</strong> {r.unit}</p>
          {r.limit && (
            <>
              <meter className={r.fault || r.raw >= r.limit ? 'over' : ''} min="0" max={r.limit} value={r.raw}
                aria-label={`${r.name} against cutoff`} />
              <span>{r.fault ? 'Fault. ' : ''}Cutoff {r.limit} {r.unit}</span>
            </>
          )}
        </div>
      ))}
    </section>
  );
}
