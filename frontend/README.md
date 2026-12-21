
# Smart EV Charger: Frontend

Dashboard for our Smart EV Charger prototype, built with React, Vite, Tailwind CSS and Lucide icons.

## Setup
Requires Node.js 20 or newer.

```
npm install
npm run dev
```

Open http://localhost:5173 (or the address Vite prints).
To check the production build, run `npm run build`.

## Current status
- Done: dashboard layout, charger status, safety gauges, interlock panel, demo scenarios
- Pending: full KPI cards, live charts, ML card, sessions, fault history, emergency stop, backend integration

All values shown are **simulated**.

## Configuration
Used once live integration is added. Copy `.env.example` to `.env`.

| Variable | Default |
|---|---|
| `VITE_API_BASE_URL` | `http://localhost:8000` |
| `VITE_WS_URL` | `ws://localhost:8000/ws/telemetry` |

## Project structure
- `src/components/`: top bar and dashboard cards
- `src/utils/`: unit conversion and status priority
- `src/data/`: demo telemetry
- `src/index.css`: colours and styles

## Safety
Hardware protections are authoritative. This dashboard does not replace the physical emergency stop.