// Order matters: the first match wins.
export function getStatus(t) {
  if (t.eStop) return { label: 'Emergency stop', tone: 'bad', note: 'The hardware reports an active emergency stop.' };
  if (t.overTemp) return { label: 'Over-temperature fault', tone: 'bad', note: 'The probe reports a temperature fault.' };
  if (t.overCurrent) return { label: 'Over-current fault', tone: 'bad', note: 'The hardware reports a current fault.' };
  if (!t.door || !t.plug) return { label: 'Interlock open', tone: 'warn', note: 'Check the cabinet door and charging gun.' };
  if (t.charging) return { label: 'Charging', tone: 'good', note: 'Energy is flowing to the vehicle.' };
  return { label: 'Idle', tone: 'idle', note: 'Ready and waiting.' };
}
