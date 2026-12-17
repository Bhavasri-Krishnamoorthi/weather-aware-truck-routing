import RiskBadge from './RiskBadge.jsx'
import {
  formatDistance,
  formatDuration,
  formatLocalTime,
  formatMeasurement,
  formatMiles,
  RISK_CATEGORIES,
  ROUTE_COLORS,
} from '../utils/formatters.js'

function CheckpointTable({ checkpoints }) {
  if (!checkpoints?.length) {
    return <p className="checkpoint-empty">Checkpoint weather is unavailable.</p>
  }

  return (
    <div className="checkpoint-table-wrap">
      <table className="checkpoint-table">
        <thead>
          <tr>
            <th>Checkpoint</th>
            <th>ETA · local</th>
            <th>Wind</th>
            <th>Rain</th>
            <th>Snow</th>
            <th>Risk</th>
          </tr>
        </thead>
        <tbody>
          {checkpoints.map((checkpoint, index) => (
            <tr key={checkpoint.checkpoint_id || index}>
              <td>
                <strong>{formatMiles(checkpoint.distance_from_origin_miles)}</strong>
                <small>
                  {checkpoint.latitude?.toFixed(3)},{' '}
                  {checkpoint.longitude?.toFixed(3)}
                </small>
              </td>
              <td>{formatLocalTime(checkpoint.estimated_arrival_utc)}</td>
              <td>{formatMeasurement(checkpoint.weather_at_eta?.wind_speed_mph, 'mph')}</td>
              <td>{formatMeasurement(checkpoint.weather_at_eta?.rain_inches_per_hour, 'in/hr', 2)}</td>
              <td>{formatMeasurement(checkpoint.weather_at_eta?.snowfall_inches_per_hour, 'in/hr', 2)}</td>
              <td>
                <RiskBadge risk={checkpoint.risk?.overall_risk || 'Unknown'} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function RiskSummary({ summary }) {
  if (!summary) {
    return <p className="summary-unavailable">Risk summary unavailable.</p>
  }

  return (
    <div className="risk-summary">
      <div className="risk-summary-topline">
        <div>
          <span className="summary-label">AVERAGE KNOWN RISK</span>
          <strong>
            {summary.average_risk_score === null
              ? 'Unknown'
              : `${Number(summary.average_risk_score).toFixed(2)} / 4`}
          </strong>
        </div>
        <div>
          <span className="summary-label">KNOWN WEATHER</span>
          <strong>{formatMiles(summary.known_weather_miles)}</strong>
        </div>
        <div>
          <span className="summary-label">UNKNOWN WEATHER</span>
          <strong>{formatMiles(summary.unknown_weather_miles)}</strong>
        </div>
      </div>
      <div className="risk-mile-grid">
        {RISK_CATEGORIES.map((risk) => (
          <div className="risk-mile-item" key={risk}>
            <RiskBadge risk={risk} />
            <span>{formatMiles(summary.risk_miles?.[risk] ?? 0)}</span>
          </div>
        ))}
      </div>
      <p className="unknown-note">
        Unknown miles stay visible and are excluded from average risk.
      </p>
    </div>
  )
}

function RouteDetails({
  route,
  routeRisk,
  rank,
  unranked,
  isRecommended,
  isSelected,
  index,
  onSelect,
}) {
  const checkpoints = routeRisk?.checkpoints || []
  return (
    <article
      className={[
        'route-card',
        isSelected ? 'route-card-selected' : '',
        isRecommended ? 'route-card-recommended' : '',
      ].filter(Boolean).join(' ')}
    >
      <button
        className="route-card-select"
        type="button"
        aria-pressed={isSelected}
        onClick={onSelect}
      >
        <span
          className="route-color-indicator"
          style={{ backgroundColor: ROUTE_COLORS[index % ROUTE_COLORS.length] }}
        />
        <span className="route-card-title">
          <span className="route-overline">
            ROUTE {index + 1}
            {route.provider ? ` · ${route.provider.toUpperCase()}` : ''}
          </span>
          <strong>{route.summary || `Driving alternative ${index + 1}`}</strong>
        </span>
        <span className="route-card-distance">
          <strong>{formatDistance(route.distance_meters)}</strong>
          <small>{formatDuration(route.duration_seconds)}</small>
        </span>
        {isRecommended && <RiskBadge risk="Recommended" />}
        {rank && !isRecommended && (
          <span className="rank-pill">RANK #{rank.rank}</span>
        )}
      </button>

      <div className="route-card-content">
        {rank?.ranking_explanation?.length > 0 && (
          <p className="ranking-explanation">
            {rank.ranking_explanation[0]}
          </p>
        )}
        {unranked && (
          <p className="unranked-explanation">
            Not ranked: {unranked.reason}
          </p>
        )}
        <RiskSummary summary={routeRisk?.risk_summary} />
        <details className="checkpoint-details">
          <summary>
            <span>Weather checkpoints</span>
            <span className="checkpoint-count">
              {checkpoints.length} sampled
            </span>
          </summary>
          <CheckpointTable checkpoints={checkpoints} />
        </details>
      </div>
    </article>
  )
}

export default RouteDetails
