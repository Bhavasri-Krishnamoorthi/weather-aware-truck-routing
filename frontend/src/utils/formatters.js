export const RISK_CATEGORIES = [
  'Low',
  'Moderate',
  'High',
  'Severe',
  'No Travel',
  'Unknown',
]

export const ROUTE_COLORS = ['#176b83', '#d17b39', '#7756a8']

const METERS_PER_MILE = 1609.344

export function formatDistance(meters) {
  const miles = Number(meters) / METERS_PER_MILE
  if (!Number.isFinite(miles)) return '—'
  return `${miles.toLocaleString(undefined, {
    maximumFractionDigits: miles < 10 ? 1 : 0,
  })} mi`
}

export function formatDuration(seconds) {
  const totalMinutes = Math.max(0, Math.round(Number(seconds) / 60))
  if (!Number.isFinite(totalMinutes)) return '—'
  const days = Math.floor(totalMinutes / 1440)
  const hours = Math.floor((totalMinutes % 1440) / 60)
  const minutes = totalMinutes % 60
  if (days) return `${days}d ${hours}h`
  if (hours) return minutes ? `${hours}h ${minutes}m` : `${hours}h`
  return `${minutes}m`
}

export function formatLocalTime(value, options = {}) {
  if (!value) return 'Time unavailable'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'Time unavailable'
  return new Intl.DateTimeFormat(undefined, {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    ...options,
  }).format(date)
}

export function formatMeasurement(value, unit, digits = 1) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) {
    return 'Unavailable'
  }
  return `${Number(value).toFixed(digits)} ${unit}`
}

export function formatMiles(value) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) {
    return '—'
  }
  return `${Number(value).toLocaleString(undefined, {
    maximumFractionDigits: 1,
  })} mi`
}

export function localDateTimeInputValue(date) {
  const pad = (value) => String(value).padStart(2, '0')
  return [
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`,
    `${pad(date.getHours())}:${pad(date.getMinutes())}`,
  ].join('T')
}

export function defaultDepartureTime() {
  const date = new Date()
  date.setMinutes(0, 0, 0)
  date.setHours(date.getHours() + 1)
  return localDateTimeInputValue(date)
}
