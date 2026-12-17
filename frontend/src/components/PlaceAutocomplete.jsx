import { useEffect, useState } from 'react'
import { getApiErrorMessage, searchPlaces } from '../services/api.js'

function PlaceAutocomplete({ label, placeholder, onSelect, icon }) {
  const [query, setQuery] = useState('')
  const [selectedPlace, setSelectedPlace] = useState(null)
  const [suggestions, setSuggestions] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const trimmedQuery = query.trim()
    if (selectedPlace || trimmedQuery.length < 2) {
      setSuggestions([])
      setLoading(false)
      setError('')
      return undefined
    }

    const controller = new AbortController()
    const timeoutId = window.setTimeout(async () => {
      setLoading(true)
      setError('')
      try {
        const result = await searchPlaces(trimmedQuery, {
          signal: controller.signal,
        })
        setSuggestions(result.results || [])
      } catch (requestError) {
        if (!controller.signal.aborted) {
          setSuggestions([])
          setError(getApiErrorMessage(requestError))
        }
      } finally {
        if (!controller.signal.aborted) setLoading(false)
      }
    }, 320)

    return () => {
      window.clearTimeout(timeoutId)
      controller.abort()
    }
  }, [query, selectedPlace])

  function handleChange(event) {
    const nextQuery = event.target.value
    setQuery(nextQuery)
    setSelectedPlace(null)
    onSelect(null)
  }

  function handleSelect(place) {
    setSelectedPlace(place)
    setSuggestions([])
    setError('')
    setQuery(
      place.name === place.address
        ? place.name
        : `${place.name} · ${place.address}`,
    )
    onSelect(place)
  }

  return (
    <div className="autocomplete-field">
      <label className="field-label" htmlFor={`place-${label}`}>
        <span className={`place-field-icon ${icon}`} aria-hidden="true">
          {icon === 'origin-icon' ? 'A' : 'B'}
        </span>
        {label}
      </label>
      <div className="autocomplete-control">
        <input
          id={`place-${label}`}
          autoComplete="off"
          value={query}
          onChange={handleChange}
          placeholder={placeholder}
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={suggestions.length > 0}
          aria-controls={`suggestions-${icon}`}
        />
        {loading && <span className="input-spinner" aria-label="Searching" />}
        {suggestions.length > 0 && (
          <div
            className="suggestions-list"
            role="listbox"
            id={`suggestions-${icon}`}
          >
            {suggestions.map((place, index) => (
              <button
                className="suggestion-option"
                type="button"
                role="option"
                aria-selected="false"
                key={`${place.latitude}:${place.longitude}:${index}`}
                onClick={() => handleSelect(place)}
              >
                <span className="suggestion-pin" aria-hidden="true">⌖</span>
                <span>
                  <strong>{place.name}</strong>
                  <small>{place.address}</small>
                </span>
              </button>
            ))}
          </div>
        )}
        {!loading &&
          !error &&
          !selectedPlace &&
          query.trim().length >= 2 &&
          suggestions.length === 0 && (
            <div className="suggestions-list suggestions-empty" role="status">
              No matching places found.
            </div>
          )}
      </div>
      {query.trim().length === 1 && (
        <span className="field-hint">Enter at least 2 characters to search.</span>
      )}
      {error && <span className="field-error">{error}</span>}
      {selectedPlace && (
        <span className="field-hint">
          {selectedPlace.latitude.toFixed(4)},{' '}
          {selectedPlace.longitude.toFixed(4)}
        </span>
      )}
    </div>
  )
}

export default PlaceAutocomplete
