# Weather-Aware Truck Routing

React + Vite dashboard for comparing driving routes with weather risk at
sampled checkpoints. The frontend calls the Django API; Mapbox credentials stay
in the backend environment.

## Run locally

1. Start Django from `E:\weather-ai\backend`:

   ```powershell
   .\venv\Scripts\python.exe manage.py runserver
   ```

2. In `E:\weather-ai\frontend`, create `.env` from `.env.example` if needed.
   Set `VITE_API_BASE_URL` to the Django API root, normally:

   ```text
   VITE_API_BASE_URL=http://127.0.0.1:8000/api
   ```

3. Install dependencies and start Vite:

   ```powershell
   npm.cmd install
   npm.cmd run dev
   ```

4. Open `http://localhost:5173`. Django CORS is configured for this origin.

Never put the Mapbox token in a `VITE_*` variable; Vite variables are exposed
to the browser. Configure `MAPBOX_ACCESS_TOKEN` in the backend instead.

## Build

```powershell
npm.cmd run build
```

The map uses OpenStreetMap tiles. Route lines and risk markers are displayed
only at returned route geometries and weather checkpoints; the heatmap does
not imply weather measurements between checkpoints.
