// Contract units: pwr is mW, energy is kWh.
export const toWatts = (mw) => (mw / 1000).toFixed(2);
export const toWattHours = (kwh) => (kwh * 1000).toFixed(1);
