import { useEffect } from 'react'
import {
  CircleMarker,
  MapContainer,
  Polyline,
  Popup,
  TileLayer,
  useMap,
} from 'react-leaflet'
import RiskBadge from './RiskBadge.jsx'
import {
  formatLocalTime,
  formatMeasurement,
  ROUTE_COLORS,
} from '../utils/formatters.js'

const RISK_COLORS = {
  Low: '#16835d',
  Moderate: '#c18a13',
  High: '#d46b25',
  Severe: '#c64142',
  'No Travel': '#742b3f',
  Unknown: '#7c8999',
}

function getPath(route) {
  return route?.geometry?.coordinates?.map(([longitude, latitude]) => [
    latitude,
    longitude,
  ]) || []
}

function MapBounds({ routes }) {
  const map = useMap()

  useEffect(() => {
    const points = routes.flatMap(getPath)
    if (points.length > 1) {
      map.fitBounds(points, { padding: [36, 36], maxZoom: 11 })
    } else if (points.length === 1) {
      map.setView(points[0], 10)
    }
  }, [map, routes])

  return null
}

function CheckpointPopup({ checkpoint, forecast }) {
  const risk = forecast?.risk
  return (
    <div className="checkpoint-popup">
      <strong>Checkpoint {checkpoint.checkpoint_id}</strong>
      <span>{formatLocalTime(forecast?.time_utc)}</span>
      <RiskBadge risk={risk?.overall_risk || 'Unknown'} />
      <div className="popup-measurements">
        <span>Wind {formatMeasurement(forecast?.wind_speed_mph, 'mph')}</span>
        <span>Rain {formatMeasurement(forecast?.rain_inches_per_hour, 'in/hr', 2)}</span>
        <span>Snow {formatMeasurement(forecast?.snowfall_inches_per_hour, 'in/hr', 2)}</span>
      </div>
    </div>
  )
}

function RouteMap({
  routes,
  selectedRouteId,
  hourlyRisk,
  forecastOffset,
  originLabel,
  destinationLabel,
  onSelectRoute,
}) {
  if (!routes.length) {
    return (
      <div className="map-empty">
        <div className="map-empty-grid" />
        <div className="map-empty-message">
          <span className="map-empty-pin" aria-hidden="true">⌖</span>
          <strong>Your route map will appear here</strong>
          <span>Enter two places to see available driving alternatives.</span>
        </div>
      </div>
    )
  }

  const selectedRoute = routes.find(
    (route) => route.route_id === selectedRouteId,
  ) || routes[0]
  const routeRisk = hourlyRisk?.routes?.find(
    (route) => route.route_id === selectedRoute.route_id,
  )
  const checkpoints = routeRisk?.checkpoints || []
  const selectedPath = getPath(selectedRoute)
  const start = selectedPath[0] || [39, -96]
  const end = selectedPath[selectedPath.length - 1] || start

  return (
    <div className="route-map">
      <MapContainer
        center={start}
        zoom={5}
        scrollWheelZoom
        className="leaflet-map"
      >
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        <MapBounds routes={routes} />

        {routes.map((route, index) => {
          const path = getPath(route)
          const selected = route.route_id === selectedRoute.route_id
          return (
            <Polyline
              key={route.route_id}
              positions={path}
              pathOptions={{
                color: ROUTE_COLORS[index % ROUTE_COLORS.length],
                weight: selected ? 6 : 4,
                opacity: selected ? 0.96 : 0.56,
              }}
              eventHandlers={{
                click: () => onSelectRoute(route.route_id),
              }}
            />
          )
        })}

        <CircleMarker
          center={start}
          radius={8}
          pathOptions={{
            color: '#ffffff',
            weight: 3,
            fillColor: '#1b8067',
            fillOpacity: 1,
          }}
        >
          <Popup>{originLabel || 'Origin'}</Popup>
        </CircleMarker>
        <CircleMarker
          center={end}
          radius={8}
          pathOptions={{
            color: '#ffffff',
            weight: 3,
            fillColor: '#ba4d4d',
            fillOpacity: 1,
          }}
        >
          <Popup>{destinationLabel || 'Destination'}</Popup>
        </CircleMarker>

        {checkpoints.map((checkpoint) => {
          const forecast = checkpoint.hourly_risk_forecast?.find(
            (record) => record.forecast_offset_hours === forecastOffset,
          )
          const risk = forecast?.risk?.overall_risk || 'Unknown'
          return (
            <CircleMarker
              key={checkpoint.checkpoint_id}
              center={[checkpoint.latitude, checkpoint.longitude]}
              radius={7}
              pathOptions={{
                color: '#ffffff',
                weight: 2,
                fillColor: RISK_COLORS[risk] || RISK_COLORS.Unknown,
                fillOpacity: 0.96,
              }}
            >
              <Popup>
                <CheckpointPopup
                  checkpoint={checkpoint}
                  forecast={forecast}
                />
              </Popup>
            </CircleMarker>
          )
        })}
      </MapContainer>
      <div className="map-route-key">
        {routes.map((route, index) => (
          <button
            type="button"
            className={
              route.route_id === selectedRoute.route_id
                ? 'map-route-key-item active'
                : 'map-route-key-item'
            }
            key={route.route_id}
            onClick={() => onSelectRoute(route.route_id)}
          >
            <span
              className="route-key-line"
              style={{ backgroundColor: ROUTE_COLORS[index % ROUTE_COLORS.length] }}
            />
            Route {index + 1}
          </button>
        ))}
        <span className="map-key-selected">
          Checkpoints shown for selected route
        </span>
      </div>
    </div>
  )
}

export default RouteMap
