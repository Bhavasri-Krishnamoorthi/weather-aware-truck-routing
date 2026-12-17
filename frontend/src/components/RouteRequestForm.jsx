import { useState } from 'react'
import PlaceAutocomplete from './PlaceAutocomplete.jsx'
import { defaultDepartureTime } from '../utils/formatters.js'

function RouteRequestForm({ onSubmit, isLoading, loadingLabel }) {
  const [origin, setOrigin] = useState(null)
  const [destination, setDestination] = useState(null)
  const [departureTime, setDepartureTime] = useState(defaultDepartureTime)
  const [loadWeight, setLoadWeight] = useState('')
  const [intervalMiles, setIntervalMiles] = useState(25)
  const [formError, setFormError] = useState('')

  function handleSubmit(event) {
    event.preventDefault()
    setFormError('')

    if (!origin || !destination) {
      setFormError('Choose an origin and destination from the place suggestions.')
      return
    }
    if (!departureTime || Number.isNaN(new Date(departureTime).getTime())) {
      setFormError('Enter a valid departure date and time.')
      return
    }

    const weight = Number(loadWeight)
    if (loadWeight.trim() === '' || !Number.isFinite(weight) || weight < 0) {
      setFormError('Enter a valid non-negative truck load weight.')
      return
    }

    onSubmit({
      origin,
      destination,
      departureTime,
      loadWeight: weight,
      intervalMiles: Number(intervalMiles),
    })
  }

  return (
    <section className="planner-card">
      <div className="planner-heading">
        <div>
          <p className="eyebrow">TRIP DETAILS</p>
          <h2>Where are you headed?</h2>
        </div>
        <span className="planner-step">
          <span>01</span> PLAN YOUR TRIP
        </span>
      </div>

      <form onSubmit={handleSubmit} noValidate>
        <div className="location-grid">
          <PlaceAutocomplete
            label="Origin"
            placeholder="Search city, address, or landmark"
            icon="origin-icon"
            onSelect={setOrigin}
          />
          <span className="route-connector" aria-hidden="true">
            <span />
          </span>
          <PlaceAutocomplete
            label="Destination"
            placeholder="Where do you want to go?"
            icon="destination-icon"
            onSelect={setDestination}
          />
        </div>

        <div className="trip-options">
          <div className="form-field">
            <label className="field-label" htmlFor="departure-time">
              Departure date &amp; time
            </label>
            <input
              id="departure-time"
              type="datetime-local"
              value={departureTime}
              onChange={(event) => setDepartureTime(event.target.value)}
              required
            />
            <span className="field-hint">Uses your local time zone.</span>
          </div>
          <div className="form-field">
            <label className="field-label" htmlFor="load-weight">
              Truck load weight
            </label>
            <div className="input-with-suffix">
              <input
                id="load-weight"
                type="number"
                min="0"
                step="any"
                value={loadWeight}
                onChange={(event) => setLoadWeight(event.target.value)}
                placeholder="e.g. 38,000"
                required
              />
              <span>lb</span>
            </div>
            <span className="field-hint">
              Wind risk uses load-specific thresholds.
            </span>
          </div>
          <div className="form-field interval-field">
            <label className="field-label" htmlFor="checkpoint-interval">
              Checkpoint spacing
            </label>
            <div className="input-with-suffix">
              <select
                id="checkpoint-interval"
                value={intervalMiles}
                onChange={(event) => setIntervalMiles(event.target.value)}
              >
                <option value={10}>10 miles</option>
                <option value={25}>25 miles</option>
                <option value={50}>50 miles</option>
              </select>
            </div>
            <span className="field-hint">Weather sampled at each checkpoint.</span>
          </div>
        </div>

        {formError && (
          <p className="form-error" role="alert">
            {formError}
          </p>
        )}

        <div className="planner-submit-row">
          <p className="planner-disclaimer">
            Compare up to three available driving routes.
          </p>
          <button className="primary-button" type="submit" disabled={isLoading}>
            {isLoading ? (
              <>
                <span className="button-spinner" />
                {loadingLabel || 'Planning route'}
              </>
            ) : (
              <>
                Plan my route
                <span aria-hidden="true">→</span>
              </>
            )}
          </button>
        </div>
      </form>
    </section>
  )
}

export default RouteRequestForm
