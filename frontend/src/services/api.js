import axios from 'axios'

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000/api'

const apiClient = axios.create({
  baseURL: API_BASE_URL.replace(/\/+$/, ''),
  timeout: 60000,
  headers: {
    Accept: 'application/json',
    'Content-Type': 'application/json',
  },
})

export function searchPlaces(query, config = {}) {
  return apiClient
    .get('/routing/places/', {
      params: { q: query, limit: 5 },
      timeout: 15000,
      ...config,
    })
    .then((response) => response.data)
}

export function getRouteCandidates(payload) {
  return apiClient
    .post('/routing/candidates/', payload)
    .then((response) => response.data)
}

export function getRouteRisk(payload) {
  return apiClient
    .post('/weather/route-risk/', payload)
    .then((response) => response.data)
}

export function getHourlyRisk(payload) {
  return apiClient
    .post('/weather/route-hourly-risk/', payload)
    .then((response) => response.data)
}

export function getRouteRecommendations(payload) {
  return apiClient
    .post('/routing/recommendations/', payload)
    .then((response) => response.data)
}

export function getApiErrorMessage(error) {
  const data = error?.response?.data

  if (typeof data?.message === 'string') {
    return data.message
  }
  if (typeof data?.error?.message === 'string') {
    return data.error.message
  }
  if (typeof data?.error === 'string') {
    return data.error
  }
  if (data?.status === 'providers_unavailable') {
    const messages = (data.provider_errors || [])
      .map((providerError) => providerError.message)
      .filter(Boolean)
    return messages.length
      ? messages.join(' ')
      : 'The routing providers could not find a route.'
  }
  if (data && typeof data === 'object') {
    const validationMessages = Object.entries(data)
      .flatMap(([field, messages]) => {
        if (!Array.isArray(messages)) return []
        return messages.map((message) => `${field}: ${message}`)
      })
    if (validationMessages.length) return validationMessages.join(' ')
  }
  if (error?.code === 'ECONNABORTED') {
    return 'The request took too long. Please try again.'
  }
  if (error?.response) {
    return `The backend returned an unexpected response (${error.response.status}).`
  }
  return error?.message || 'Unable to reach the backend. Check that it is running.'
}
