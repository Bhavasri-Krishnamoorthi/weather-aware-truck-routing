const RISK_CLASS = {
  Low: 'low',
  Moderate: 'moderate',
  High: 'high',
  Severe: 'severe',
  'No Travel': 'no-travel',
  Unknown: 'unknown',
  Recommended: 'recommended',
}

function RiskBadge({ risk }) {
  const label = risk || 'Unknown'
  const className = RISK_CLASS[label] || 'unknown'
  return <span className={`risk-badge risk-${className}`}>{label}</span>
}

export default RiskBadge
