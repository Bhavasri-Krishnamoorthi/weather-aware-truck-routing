import { useMemo, useState } from 'react'
import ForecastControl from './components/ForecastControl.jsx'
import RiskBadge from './components/RiskBadge.jsx'
import RouteDetails from './components/RouteDetails.jsx'
import RouteMap from './components/RouteMap.jsx'
import RouteRequestForm from './components/RouteRequestForm.jsx'
import {
  getHourlyRisk,
  getRouteRecommendations,
  getRouteRisk,
  getRouteCandidates,
  getApiErrorMessage,
} from './services/api.js'
import { RISK_CATEGORIES } from './utils/formatters.js'
import './App.css'

function App() {
  const [routes, setRoutes] = useState([])
  const [routeRisk, setRouteRisk] = useState(null)
  const [hourlyRisk, setHourlyRisk] = useState(null)
  const [recommendation, setRecommendation] = useState(null)
  const [selectedRouteId, setSelectedRouteId] = useState(null)
  const [forecastOffset, setForecastOffset] = useState(0)
  const [loading, setLoading] = useState(false)
  const [stage, setStage] = useState('')
  const [error, setError] = useState('')
  const [warning, setWarning] = useState('')
  const [routeNotice, setRouteNotice] = useState('')
  const [originLabel, setOriginLabel] = useState('')
  const [destinationLabel, setDestinationLabel] = useState('')

  const selectedRoute = useMemo(
    () => routes.find((route) => route.route_id === selectedRouteId) || null,
    [routes, selectedRouteId],
  )

  async function handlePlanTrip(formValues) {
    setLoading(true)
    setStage('Finding route alternatives')
    setError('')
    setWarning('')
    setRouteNotice('')
    setRouteRisk(null)
    setHourlyRisk(null)
    setRecommendation(null)
    setRoutes([])
    setSelectedRouteId(null)
    setForecastOffset(0)
    setOriginLabel(formValues.origin.name)
    setDestinationLabel(formValues.destination.name)

    try {
      const candidateResponse = await getRouteCandidates({
        origin_latitude: formValues.origin.latitude,
        origin_longitude: formValues.origin.longitude,
        destination_latitude: formValues.destination.latitude,
        destination_longitude: formValues.destination.longitude,
        max_routes: 3,
      })
      const candidates = candidateResponse.routes || []
      if (!candidates.length) {
        throw new Error('No route alternatives were returned for these places.')
      }

      setRoutes(candidates)
      setSelectedRouteId(candidates[0].route_id)
      if (candidateResponse.status === 'insufficient_routes') {
        setRouteNotice(
          `Only ${candidateResponse.available_count} route alternative${candidateResponse.available_count === 1 ? '' : 's'} were available.`,
        )
      }

      const departureTime = new Date(formValues.departureTime).toISOString()
      const weatherRequest = {
        routes: candidates,
        departure_time: departureTime,
        interval_miles: formValues.intervalMiles,
        load_weight: formValues.loadWeight,
      }

      setStage('Checking checkpoint weather and risk')
      const [riskResult, hourlyResult] = await Promise.allSettled([
        getRouteRisk(weatherRequest),
        getHourlyRisk(weatherRequest),
      ])

      if (riskResult.status === 'rejected') {
        throw riskResult.reason
      }
      setRouteRisk(riskResult.value)

      if (hourlyResult.status === 'fulfilled') {
        setHourlyRisk(hourlyResult.value)
      } else {
        setWarning(
          `Route risk is available, but the hourly forecast could not be loaded: ${getApiErrorMessage(hourlyResult.reason)}`,
        )
      }

      setStage('Ranking route alternatives')
      const riskSummaries = (riskResult.value.routes || []).map((route) => ({
        route_id: route.route_id,
        risk_summary: route.risk_summary,
      }))
      const recommendationResult = await getRouteRecommendations({
        candidates,
        risk_summaries: riskSummaries,
      })
      setRecommendation(recommendationResult)
      if (recommendationResult.recommended_route?.route_id) {
        setSelectedRouteId(recommendationResult.recommended_route.route_id)
      }
    } catch (requestError) {
      setError(getApiErrorMessage(requestError))
    } finally {
      setLoading(false)
      setStage('')
    }
  }

  const recommendedRouteId = recommendation?.recommended_route?.route_id

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="/" aria-label="Weather route planner home">
          <span className="brand-mark" aria-hidden="true">
            <svg viewBox="0 0 32 32" fill="none">
              <path
                d="M5 24.5c5.8-1.6 8.1-9.4 13.8-11.1 3.2-.9 6.1.1 8.2 2.6"
                stroke="currentColor"
                strokeWidth="2.4"
                strokeLinecap="round"
              />
              <circle cx="7" cy="24" r="3" fill="currentColor" />
              <circle cx="25" cy="16" r="3" fill="currentColor" />
              <path
                d="M20.5 5.5h6M22.5 9.5h6"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
              />
            </svg>
          </span>
          <span>
            <strong>WAYFINDER</strong>
            <small>WEATHER ROUTING</small>
          </span>
        </a>
        <div className="topbar-note">
          <span className="status-dot" />
          Route-aware weather intelligence
        </div>
      </header>

      <main className="page-content">
        <section className="intro">
          <div className="intro-copy">
            <p className="eyebrow">PLAN WITH THE CONDITIONS IN MIND</p>
            <h1>Find a safer way forward.</h1>
            <p className="intro-text">
              Compare driving alternatives with weather risk at sampled
              checkpoints, tailored to your truck load.
            </p>
          </div>
          <div className="intro-mark" aria-hidden="true">
            <span className="intro-mark-line" />
            <span className="intro-mark-dot intro-mark-dot-start" />
            <span className="intro-mark-dot intro-mark-dot-end" />
            <span className="intro-mark-cloud">☁</span>
          </div>
        </section>

        <RouteRequestForm
          onSubmit={handlePlanTrip}
          isLoading={loading}
          loadingLabel={stage}
        />

        {error && (
          <div className="notice notice-error" role="alert">
            <span className="notice-symbol">!</span>
            <div>
              <strong>We couldn’t complete the route plan.</strong>
              <p>{error}</p>
            </div>
          </div>
        )}
        {warning && (
          <div className="notice notice-warning" role="status">
            <span className="notice-symbol">i</span>
            <div>
              <strong>Partial forecast data</strong>
              <p>{warning}</p>
            </div>
          </div>
        )}
        {routeNotice && !error && (
          <div className="notice notice-info" role="status">
            {routeNotice}
          </div>
        )}

        {recommendation?.recommended_route && (
          <section className="recommendation-banner" aria-live="polite">
            <div className="recommendation-icon" aria-hidden="true">
              ✓
            </div>
            <div className="recommendation-copy">
              <p className="eyebrow">SAFEST AVAILABLE OPTION</p>
              <h2>
                {recommendation.recommended_route.summary ||
                  `Route via ${recommendation.recommended_route.provider}`}
              </h2>
              <p>
                {recommendation.recommendation_explanation ||
                  'Ranked using severe miles, high miles, known-weather average risk, then duration.'}
              </p>
            </div>
            <RiskBadge risk="Recommended" />
          </section>
        )}
        {recommendation?.status === 'no_recommendation' && (
          <div className="notice notice-warning" role="status">
            Routes are shown, but none had a complete and consistent risk
            summary with known-weather miles, so no safest route could be
            recommended.
          </div>
        )}

        <section className="results-section">
          <div className="section-heading">
            <div>
              <p className="eyebrow">ROUTE OVERVIEW</p>
              <h2>
                {routes.length
                  ? `${routes.length} route alternative${routes.length === 1 ? '' : 's'}`
                  : 'Your route overview'}
              </h2>
            </div>
            {routes.length > 0 && (
              <p className="section-side-note">
                {originLabel} <span aria-hidden="true">→</span>{' '}
                {destinationLabel}
              </p>
            )}
          </div>

          <div className="map-panel">
            <div className="map-panel-heading">
              <div>
                <h3>Route map</h3>
                <p>
                  {routes.length
                    ? 'Select an alternative to inspect its checkpoint forecast.'
                    : 'Your route alternatives will appear here.'}
                </p>
              </div>
              {hourlyRisk && (
                <ForecastControl
                  forecastStartUtc={hourlyRisk.forecast_start_utc}
                  forecastOffset={forecastOffset}
                  onChange={setForecastOffset}
                />
              )}
            </div>
            <RouteMap
              routes={routes}
              selectedRouteId={selectedRouteId}
              hourlyRisk={hourlyRisk}
              forecastOffset={forecastOffset}
              originLabel={originLabel}
              destinationLabel={destinationLabel}
              onSelectRoute={setSelectedRouteId}
            />
            <div className="map-footnote">
              <span className="map-footnote-icon" aria-hidden="true">i</span>
              Checkpoint-based forecast only. Weather is sampled at the
              displayed checkpoints; conditions between them are not measured
              by this heatmap.
            </div>
          </div>

          <div className="risk-legend" aria-label="Risk category legend">
            <span className="legend-title">RISK KEY</span>
            {RISK_CATEGORIES.map((risk) => (
              <span className="legend-item" key={risk}>
                <RiskBadge risk={risk} />
              </span>
            ))}
          </div>

          {routes.length > 0 && (
            <div className="route-list-heading">
              <div>
                <p className="eyebrow">COMPARE OPTIONS</p>
                <h2>Route details</h2>
              </div>
              <span className="route-count">
                {recommendation?.ranked_routes?.length || 0} ranked
              </span>
            </div>
          )}

          <div className="route-cards">
            {routes.map((route, index) => (
              <RouteDetails
                key={route.route_id}
                route={route}
                routeRisk={routeRisk?.routes?.find(
                  (item) => item.route_id === route.route_id,
                )}
                rank={recommendation?.ranked_routes?.find(
                  (item) => item.route_id === route.route_id,
                )}
                unranked={recommendation?.unranked_routes?.find(
                  (item) => item.route_id === route.route_id,
                )}
                isRecommended={route.route_id === recommendedRouteId}
                isSelected={route.route_id === selectedRouteId}
                index={index}
                onSelect={() => setSelectedRouteId(route.route_id)}
              />
            ))}
          </div>

          {routes.length === 0 && (
            <div className="empty-state">
              <div className="empty-state-icon" aria-hidden="true">
                <svg viewBox="0 0 48 48" fill="none">
                  <path
                    d="M8 36c9-2 10-17 20-20 5-2 9 0 12 4"
                    stroke="currentColor"
                    strokeWidth="2.4"
                    strokeLinecap="round"
                  />
                  <circle cx="9" cy="36" r="4" fill="currentColor" />
                  <circle cx="39" cy="20" r="4" fill="currentColor" />
                </svg>
              </div>
              <h3>Ready when you are</h3>
              <p>
                Choose your origin and destination to compare routes with
                checkpoint weather risk.
              </p>
            </div>
          )}
        </section>
      </main>

      <footer className="site-footer">
        <span>WAYFINDER · WEATHER-AWARE TRUCK ROUTING</span>
        <span>Forecasts are estimates. Always follow current road advisories.</span>
      </footer>
    </div>
  )
}

export default App
