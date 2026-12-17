import { formatLocalTime } from '../utils/formatters.js'

function ForecastControl({
  forecastStartUtc,
  forecastOffset,
  onChange,
}) {
  const selectedTimestamp = forecastStartUtc
    ? new Date(
        new Date(forecastStartUtc).getTime() +
          Number(forecastOffset) * 60 * 60 * 1000,
      ).toISOString()
    : null

  return (
    <div className="forecast-control">
      <div className="forecast-readout">
        <div>
          <span className="forecast-label">FORECAST HOUR</span>
          <strong>+{forecastOffset}h</strong>
        </div>
        <div className="forecast-local-time">
          <span className="forecast-label">YOUR LOCAL TIME</span>
          <strong>{formatLocalTime(selectedTimestamp)}</strong>
        </div>
      </div>
      <div className="slider-row">
        <span>0h</span>
        <input
          type="range"
          min="0"
          max="48"
          step="1"
          value={forecastOffset}
          onChange={(event) => onChange(Number(event.target.value))}
          aria-label="Forecast hours from forecast start"
          aria-valuetext={`Plus ${forecastOffset} hours`}
        />
        <span>48h</span>
      </div>
      <p className="forecast-reference">
        Offset from first forecast timestamp · displayed in your local time
      </p>
    </div>
  )
}

export default ForecastControl
