// SIMULATED values only. Never mix these with live data.
const base = { door: true, plug: true, volt: 5.02, curr: 340.5, pwr: 1709.3, energy: 0.4125,
  temp: 26.5, overTemp: false, overCurrent: false, eStop: false, charging: true };
export const scenarios = {
  'Normal charging': base,
  'Door open': { ...base, door: false, charging: false, curr: 0, pwr: 0 },
  'Over-temperature': { ...base, temp: 39.2, overTemp: true, charging: false, curr: 0, pwr: 0 },
  'Over-current': { ...base, curr: 846, overCurrent: true, charging: false, pwr: 0 },
  'Emergency stop': { ...base, eStop: true, charging: false, curr: 0, pwr: 0 },
};
