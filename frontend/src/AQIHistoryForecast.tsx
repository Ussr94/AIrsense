import { useEffect, useMemo, useState } from 'react'

type Props = {
  latitude: number | null
  longitude: number | null
  location: string
}

type HourlyAir = {
  time: string[]
  pm2_5: (number | null)[]
}

type DaySummary = {
  date: string
  label: string
  kind: 'history' | 'today' | 'forecast'
  meanPm25: number
  pm25SubIndex: number
  samples: number
}

function pm25SubIndex(value: number): number {
  // India CPCB PM2.5 concentration breakpoints (µg/m³), linearly interpolated.
  const bands: [number, number, number, number][] = [
    [0, 30, 0, 50],
    [31, 60, 51, 100],
    [61, 90, 101, 200],
    [91, 120, 201, 300],
    [121, 250, 301, 400],
    [251, 500, 401, 500],
  ]
  const v = Math.max(0, value)
  for (const [low, high, indexLow, indexHigh] of bands) {
    if (v <= high) {
      return Math.round(((indexHigh - indexLow) / (high - low)) * (v - low) + indexLow)
    }
  }
  return 500
}

function category(index: number) {
  if (index <= 50) return 'Good'
  if (index <= 100) return 'Satisfactory'
  if (index <= 200) return 'Moderate'
  if (index <= 300) return 'Poor'
  if (index <= 400) return 'Very Poor'
  return 'Severe'
}

export default function AQIHistoryForecast({ latitude, longitude, location }: Props) {
  const [days, setDays] = useState<DaySummary[]>([])
  const [loading, setLoading] = useState(false)
  const [message, setMessage] = useState('')

  useEffect(() => {
    if (latitude === null || longitude === null) {
      setDays([])
      setMessage('Choose a location to load its air-quality history and forecast.')
      return
    }

    const controller = new AbortController()
    async function load() {
      setLoading(true)
      setMessage('')
      try {
        const params = new URLSearchParams({
          latitude: String(latitude),
          longitude: String(longitude),
          hourly: 'pm2_5',
          past_days: '2',
          forecast_days: '2',
          timezone: 'auto',
        })
        const response = await fetch(`https://air-quality-api.open-meteo.com/v1/air-quality?${params}`, {
          signal: controller.signal,
        })
        if (!response.ok) throw new Error('Air-quality history/forecast service is unavailable.')
        const body = await response.json()
        const hourly = body.hourly as HourlyAir | undefined
        if (!hourly?.time?.length || !hourly.pm2_5?.length) {
          throw new Error('No PM2.5 history or forecast was returned for this location.')
        }

        const grouped = new Map<string, number[]>()
        hourly.time.forEach((time, index) => {
          const value = hourly.pm2_5[index]
          if (value === null || !Number.isFinite(Number(value))) return
          const date = String(time).slice(0, 10)
          const values = grouped.get(date) || []
          values.push(Number(value))
          grouped.set(date, values)
        })

        const today = new Intl.DateTimeFormat('en-CA', {
          timeZone: body.timezone || 'auto',
          year: 'numeric',
          month: '2-digit',
          day: '2-digit',
        }).format(new Date())

        const summaries: DaySummary[] = [...grouped.entries()]
          .sort(([a], [b]) => a.localeCompare(b))
          .map(([date, values]) => {
            const meanPm25 = values.reduce((sum, value) => sum + value, 0) / values.length
            const kind = date < today ? 'history' : date === today ? 'today' : 'forecast'
            return {
              date,
              label: new Date(`${date}T12:00:00`).toLocaleDateString('en-IN', {
                weekday: 'short', day: 'numeric', month: 'short',
              }),
              kind,
              meanPm25: Number(meanPm25.toFixed(1)),
              pm25SubIndex: pm25SubIndex(meanPm25),
              samples: values.length,
            }
          })

        setDays(summaries)
        setMessage('Hourly PM2.5 data grouped into daily averages. Forecast values are modelled estimates, not measurements.')
      } catch (error) {
        if (error instanceof Error && error.name === 'AbortError') return
        setDays([])
        setMessage(error instanceof Error ? error.message : 'Could not load air-quality history.')
      } finally {
        if (!controller.signal.aborted) setLoading(false)
      }
    }
    void load()
    return () => controller.abort()
  }, [latitude, longitude])

  const history = useMemo(() => days.filter((day) => day.kind === 'history'), [days])
  const current = useMemo(() => days.filter((day) => day.kind === 'today'), [days])
  const forecast = useMemo(() => days.filter((day) => day.kind === 'forecast'), [days])

  return (
    <section className="panel aqi-history-panel" aria-label="Two-day air-quality history and forecast">
      <div className="panel-heading">
        <div>
          <p className="eyebrow">AIR QUALITY TIMELINE</p>
          <h2>Past 2 days · Today · Next 2 days</h2>
          <p className="chart-footnote">{location} · PM2.5 daily average and estimated CPCB sub-index</p>
        </div>
        <button className="button button-outline" type="button" onClick={() => {
          if (latitude !== null && longitude !== null) {
            setDays([])
            setMessage('Refresh the page to reload the latest data.')
          }
        }} disabled={loading || latitude === null || longitude === null}>
          {loading ? 'Loading…' : 'Updated by location'}
        </button>
      </div>

      {loading && <p className="location-message">Loading hourly historical and forecast PM2.5…</p>}
      {days.length > 0 && (
        <div className="aqi-day-groups">
          {[
            { title: 'Previous 2 days', items: history },
            { title: 'Today', items: current },
            { title: 'Next 2 days · forecast', items: forecast },
          ].map((group) => (
            <div className="aqi-day-group" key={group.title}>
              <h3>{group.title}</h3>
              {group.items.length ? group.items.map((day) => (
                <article className="aqi-day-card" key={day.date}>
                  <div>
                    <strong>{day.label}</strong>
                    <span>{day.samples} hourly values · PM2.5 {day.meanPm25} µg/m³</span>
                  </div>
                  <div className="aqi-day-index">
                    <strong>{day.pm25SubIndex}</strong>
                    <span>{category(day.pm25SubIndex)}</span>
                  </div>
                </article>
              )) : <p className="chart-footnote">No data returned for this period.</p>}
            </div>
          ))}
        </div>
      )}
      {message && <p className="chart-footnote">{message}</p>}
      <p className="chart-footnote">
        Important: this is a PM2.5 sub-index estimate, not the official composite CPCB AQI. Forecasts are Open-Meteo model estimates and may differ from station observations.
      </p>
    </section>
  )
}
