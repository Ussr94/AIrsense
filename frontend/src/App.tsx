import { useEffect, useRef, useState, type FormEvent } from 'react'
import MapCanvas, { type MapRoute, type MapStation } from './MapCanvas'
import AQIHistoryForecast from './AQIHistoryForecast'
import './App.css'
import './AppEnhancements.css'
import './AppRedesign.css'
import './AppWeather.css'

const API = (import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8001').replace(/\/+$/, '')

type ApiState = 'checking' | 'online' | 'offline'
type Coordinates = { latitude: number; longitude: number }
type LiveLocation = Coordinates & {
  accuracy: number
  timestamp: number
}
type TripPlace = Coordinates & { label: string }
type AirReading = {
  parameter: string
  units: string | null
  value: number
  datetime: string | null
  station: string
}
type WeatherSummary = {
  location: string
  temperature_c: number | null
  description: string | null
  humidity_pct: number | null
  wind_speed_m_s: number | null
  observed_at: string
  stored: number
}
type TrendPoint = { time: string; value: number }
type WeatherHour = {
  time: string
  temperature: number
  precipitation: number
  humidity: number
  wind: number
  uv: number
  code: number
}
type WeatherArchivePoint = { date: string; max: number; min: number; precipitation: number }
type WeatherMetric = 'temperature' | 'precipitation' | 'humidity' | 'wind'
type RouteAirSummary = {
  route_index: number
  sample_count: number
  measured_count: number
  mean_pm25: number | null
}
type ForecastResponse = {
  source: string
  forecast: { hours_ahead: number; predicted_pm25: number }[]
  units: string
  lookback_hours: number
  is_live: boolean
  note: string
  station: string
  input_period: {
    readings_used: number
    start_timestamp: string
    end_timestamp: string
    latest_data_age_hours?: number
  }
  mode?: string
  unit_warning?: string
}

type ExposureRecord = {
  date: string
  from: string
  to: string
  pm25: number | null
  route: string
}

function App() {
  const [isAuthenticated, setIsAuthenticated] = useState(false)
  const [loginUserId, setLoginUserId] = useState('')
  const [loginPassword, setLoginPassword] = useState('')
  const [signedInUser, setSignedInUser] = useState('')
  const [loginMessage, setLoginMessage] = useState('')

  const [apiState, setApiState] = useState<ApiState>('checking')
  const [influxState, setInfluxState] = useState<ApiState>('checking')
  const [openaqConfigured, setOpenAQConfigured] = useState<boolean | null>(null)
  const [weatherConfigured, setWeatherConfigured] = useState<boolean | null>(null)

  const [coordinates, setCoordinates] = useState<Coordinates | null>(null)
  const [mapCenter, setMapCenter] = useState<Coordinates | null>(null)
  const [location, setLocation] = useState('Pune, Maharashtra, India')
  const [locationInput, setLocationInput] = useState('Pune, Maharashtra, India')
  const [locationMessage, setLocationMessage] = useState('')

  const [airReadings, setAirReadings] = useState<AirReading[]>([])
  const [airStation, setAirStation] = useState('')
  const [airStationDistance, setAirStationDistance] = useState<number | null>(null)
  const [airLoading, setAirLoading] = useState(false)
  const [airMessage, setAirMessage] = useState('')

  const [areaStations, setAreaStations] = useState<MapStation[]>([])
  const [areaRadius, setAreaRadius] = useState('10000')
  const [areaLoading, setAreaLoading] = useState(false)
  const [areaMessage, setAreaMessage] = useState('')

  const [trendPoints, setTrendPoints] = useState<TrendPoint[]>([])
  const [forecastData, setForecastData] = useState<ForecastResponse | null>(null)
  const [forecastLoading, setForecastLoading] = useState(false)
  const [forecastMessage, setForecastMessage] = useState('')

  const [weather, setWeather] = useState<WeatherSummary | null>(null)
  const [weatherLoading, setWeatherLoading] = useState(false)
  const [weatherMessage, setWeatherMessage] = useState('')
  const [weatherHours, setWeatherHours] = useState<WeatherHour[]>([])
  const [weatherArchive, setWeatherArchive] = useState<WeatherArchivePoint[]>([])
  const [weatherOutlookLoading, setWeatherOutlookLoading] = useState(false)
  const [weatherOutlookMessage, setWeatherOutlookMessage] = useState('')
  const [weatherMetric, setWeatherMetric] = useState<WeatherMetric>('temperature')
  const [temperatureUnit, setTemperatureUnit] = useState<'C' | 'F'>('C')
  const [archivePeriod, setArchivePeriod] = useState<'30' | '365'>('365')

  const [tripFrom, setTripFrom] = useState('')
  const [tripTo, setTripTo] = useState('')
  const [tripStart, setTripStart] = useState<TripPlace | null>(null)
  const [tripEnd, setTripEnd] = useState<TripPlace | null>(null)
  const [tripRoutes, setTripRoutes] = useState<MapRoute[]>([])
  const [selectedRoute, setSelectedRoute] = useState<number | null>(null)
  const [routeAirSummary, setRouteAirSummary] = useState<RouteAirSummary[]>([])
  const [tripLoading, setTripLoading] = useState(false)
  const [tripMessage, setTripMessage] = useState('')

  const [mapFullscreen, setMapFullscreen] = useState(false)
  const [mapFallbackExpanded, setMapFallbackExpanded] = useState(false)
  const [liveLocation, setLiveLocation] = useState<LiveLocation | null>(null)

const [gpsStatus, setGpsStatus] = useState<
  'idle' | 'locating' | 'active' | 'error'
>('idle')

const [gpsMessage, setGpsMessage] = useState('')

const watchIdRef = useRef<number | null>(null)
// Each location change gets a generation ID so late responses from an older
// city (or a GPS refresh started before a manual search) cannot replace it.
const locationRequestRef = useRef(0)
const lastAutoRefreshRef = useRef<{
  latitude: number
  longitude: number
  refreshedAt: number
} | null>(null)
const lastMapCenterRef = useRef<Coordinates | null>(null)

  // Milestone 3: user preferences
  const [theme, setTheme] = useState<'light' | 'dark'>(() => {
    return (localStorage.getItem('airsense-theme') as 'light' | 'dark') || 'light'
  })
  const [healthSensitivity, setHealthSensitivity] = useState(
    () => localStorage.getItem('airsense-health') || 'medium',
  )
  const [healthCategory, setHealthCategory] = useState(
    () => localStorage.getItem('airsense-category') || 'general',
  )
  const [profileName, setProfileName] = useState(
    () => localStorage.getItem('airsense-profile-name') || '',
  )
  const [profileAge, setProfileAge] = useState(
    () => localStorage.getItem('airsense-profile-age') || '',
  )
  const [healthConditions, setHealthConditions] = useState(
    () => localStorage.getItem('airsense-health-conditions') || '',
  )
  const [profileSaved, setProfileSaved] = useState(false)
  const [alertMessage, setAlertMessage] = useState('')
  const lastPm25AlertRef = useRef<string>(localStorage.getItem('airsense-last-pm25-alert') || '')
  const [notificationsEnabled, setNotificationsEnabled] = useState(
    () => localStorage.getItem('airsense-notifications') === 'true',
  )
  const [notificationThreshold, setNotificationThreshold] = useState(
    () => localStorage.getItem('airsense-threshold') || '35',
  )
  const [exposureHistory, setExposureHistory] = useState<ExposureRecord[]>(() => {
    try {
      return JSON.parse(localStorage.getItem('airsense-exposure-history') || '[]')
    } catch {
      return []
    }
  })
  const [activeSection, setActiveSection] = useState('overview')
  const [mobileNavOpen, setMobileNavOpen] = useState(false)

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    localStorage.setItem('airsense-theme', theme)
  }, [theme])

  useEffect(() => {
    localStorage.setItem('airsense-health', healthSensitivity)
    localStorage.setItem('airsense-category', healthCategory)
  }, [healthSensitivity, healthCategory])

  useEffect(() => {
    localStorage.setItem('airsense-notifications', String(notificationsEnabled))
    localStorage.setItem('airsense-threshold', notificationThreshold)
  }, [notificationsEnabled, notificationThreshold])

  useEffect(() => {
    localStorage.setItem('airsense-exposure-history', JSON.stringify(exposureHistory))
  }, [exposureHistory])

  useEffect(() => {
    const handleFullscreenChange = () =>
      setMapFullscreen(document.fullscreenElement?.id === 'map')
    document.addEventListener('fullscreenchange', handleFullscreenChange)
    return () => document.removeEventListener('fullscreenchange', handleFullscreenChange)
  }, [])

  // Stop the browser GPS watcher when this component unmounts.
  useEffect(() => {
    return () => {
      if (watchIdRef.current !== null && navigator.geolocation) {
        navigator.geolocation.clearWatch(watchIdRef.current)
        watchIdRef.current = null
      }
    }
  }, [])

  useEffect(() => {
    fetch(`${API}/health`)
      .then((response) => {
        if (!response.ok) throw new Error()
        setApiState('online')
      })
      .catch(() => setApiState('offline'))

    fetch(`${API}/health/influxdb`)
      .then((response) => {
        if (!response.ok) throw new Error()
        setInfluxState('online')
      })
      .catch(() => setInfluxState('offline'))

    fetch(`${API}/health/connections`)
      .then((response) => response.json())
      .then((body) => {
        setOpenAQConfigured(Boolean(body.openaq_configured))
        setWeatherConfigured(Boolean(body.weather_configured))
      })
      .catch(() => {
        setOpenAQConfigured(false)
        setWeatherConfigured(false)
      })
  }, [])

  useEffect(() => {
    if (activeSection === 'weather' && coordinates) {
      void loadWeatherOutlook(coordinates)
    }
  }, [activeSection, coordinates, archivePeriod])

  function handleLogin(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const user = loginUserId.trim()
    if (!user || !loginPassword) {
      setLoginMessage('Enter both your login ID and password.')
      return
    }
    setSignedInUser(user)
    setIsAuthenticated(true)
    setLoginPassword('')
    setLoginMessage('')
  }

  function handleSignOut() {
    setIsAuthenticated(false)
    setLoginUserId('')
    setLoginPassword('')
    setSignedInUser('')
  }

  async function geocodePlace(query: string): Promise<TripPlace> {
    const response = await fetch(`${API}/api/geocode?name=${encodeURIComponent(query)}`)
    const body = await response.json()
    if (!response.ok) throw new Error(body.detail || `Could not find ${query}.`)
    const place = body.results?.[0]
    if (!place) throw new Error(body.message || `Place not found: ${query}`)
    return {
      label: [place.name, place.admin1, place.country].filter(Boolean).join(', '),
      latitude: place.latitude,
      longitude: place.longitude,
    }
  }

  function clearLocationData() {
    setAirReadings([])
    setAreaStations([])
    setTrendPoints([])
    setWeatherHours([])
    setWeatherArchive([])
    setAirStation('')
    setAirStationDistance(null)
    setAirMessage('')
    setWeather(null)
    setWeatherMessage('')
  }

  async function setSelectedLocation(query: string) {
    const requestId = ++locationRequestRef.current
    // A manually selected location takes precedence over an active GPS watch.
    stopLiveTracking()
    setLocationMessage('Looking up location...')
    clearLocationData()
    setAirLoading(true)
    setAreaLoading(true)
    setWeatherLoading(true)

    try {
      const place = await geocodePlace(query)
      if (requestId !== locationRequestRef.current) return

      const point: Coordinates = {
        latitude: place.latitude,
        longitude: place.longitude,
      }
      setLocation(place.label)
      setLocationInput(place.label)
      setCoordinates(point)
      setMapCenter(point)
      lastMapCenterRef.current = point
      setLocationMessage(`Location set to ${place.label}. Loading local data...`)

      // Pass the newly geocoded coordinates directly. Do not read React state
      // immediately after setCoordinates(), because state updates are async.
      await Promise.allSettled([
        loadNearbyAir(point, requestId),
        loadAreaStations(point, requestId),
        loadWeather(point, requestId),
      ])
      if (requestId === locationRequestRef.current) {
        setLocationMessage(`Location set to ${place.label}.`)
      }
    } catch (error) {
      if (requestId === locationRequestRef.current) {
        setLocationMessage(error instanceof Error ? error.message : 'Location lookup failed.')
      }
    } finally {
      if (requestId === locationRequestRef.current) {
        setAirLoading(false)
        setAreaLoading(false)
        setWeatherLoading(false)
      }
    }
  }

  async function saveLocation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const query = locationInput.trim()
    if (!query) return
    await setSelectedLocation(query)
  }

  async function selectCity(city: string) {
    setLocationInput(city)
    await setSelectedLocation(city)
  }

  function distanceBetweenMeters(a: Coordinates, b: Coordinates) {
    const earthRadiusMeters = 6_371_000
    const toRadians = (degrees: number) => (degrees * Math.PI) / 180
    const latitudeDifference = toRadians(b.latitude - a.latitude)
    const longitudeDifference = toRadians(b.longitude - a.longitude)
    const latitudeA = toRadians(a.latitude)
    const latitudeB = toRadians(b.latitude)

    const haversine =
      Math.sin(latitudeDifference / 2) ** 2 +
      Math.cos(latitudeA) *
        Math.cos(latitudeB) *
        Math.sin(longitudeDifference / 2) ** 2

    return 2 * earthRadiusMeters * Math.asin(Math.sqrt(haversine))
  }

  function startLiveTracking() {
    if (!navigator.geolocation) {
      setGpsStatus('error')
      setGpsMessage('GPS is not supported by this browser.')
      return
    }

    if (watchIdRef.current !== null) return

    setGpsStatus('locating')
    setGpsMessage('Waiting for your device location...')

    watchIdRef.current = navigator.geolocation.watchPosition(
      ({ coords, timestamp }) => {
        const point: LiveLocation = {
          latitude: coords.latitude,
          longitude: coords.longitude,
          accuracy: coords.accuracy,
          timestamp,
        }

        setLiveLocation(point)
        setCoordinates({ latitude: point.latitude, longitude: point.longitude })

        const previousMapCenter = lastMapCenterRef.current
        if (!previousMapCenter || distanceBetweenMeters(previousMapCenter, point) >= 100) {
          setMapCenter(point)
          lastMapCenterRef.current = point
        }

        const coordinateLabel =
          `${point.latitude.toFixed(5)}, ${point.longitude.toFixed(5)}`
        setLocation(`Live location: ${coordinateLabel}`)
        setLocationInput(coordinateLabel)
        setGpsStatus('active')
        setGpsMessage(
          `GPS active · Accuracy approximately ${Math.round(point.accuracy)} metres`,
        )

        // Refresh OpenAQ on the first fix, then only after 500 m movement
        // and at least 60 seconds since the previous automatic refresh.
        const previousRefresh = lastAutoRefreshRef.current
        const movedEnough =
          !previousRefresh || distanceBetweenMeters(previousRefresh, point) >= 500
        const waitedLongEnough =
          !previousRefresh || Date.now() - previousRefresh.refreshedAt >= 60_000

        if (movedEnough && waitedLongEnough) {
          lastAutoRefreshRef.current = {
            latitude: point.latitude,
            longitude: point.longitude,
            refreshedAt: Date.now(),
          }
          void loadNearbyAir(point)
          void loadAreaStations(point)
        }
      },
      (error) => {
        if (watchIdRef.current !== null) {
          navigator.geolocation.clearWatch(watchIdRef.current)
          watchIdRef.current = null
        }

        setGpsStatus('error')
        const messages: Record<number, string> = {
          1: 'Location permission denied. Allow location access in your browser settings.',
          2: 'Your device could not determine its location.',
          3: 'Location request timed out. Try starting tracking again.',
        }
        setGpsMessage(messages[error.code] || 'Unable to obtain your location.')
      },
      {
        enableHighAccuracy: true,
        maximumAge: 5_000,
        timeout: 20_000,
      },
    )
  }

  function stopLiveTracking() {
    if (watchIdRef.current !== null && navigator.geolocation) {
      navigator.geolocation.clearWatch(watchIdRef.current)
      watchIdRef.current = null
    }

    setGpsStatus('idle')
    setGpsMessage('Live location tracking stopped. The last known position remains on the map.')
  }

  async function loadNearbyAir(
    point: Coordinates | null = coordinates,
    requestId = locationRequestRef.current,
  ) {
    if (!point) {
      setAirMessage('Choose a location first.')
      return
    }
    setAirLoading(true)
    setAirMessage('Searching nearby OpenAQ monitoring stations...')
    try {
      const params = new URLSearchParams({
        latitude: String(point.latitude),
        longitude: String(point.longitude),
        radius: areaRadius,
      })
      const response = await fetch(`${API}/api/openaq/nearby?${params}`)
      const body = await response.json()
      if (!response.ok) throw new Error(body.detail || 'Could not load readings.')
      if (requestId !== locationRequestRef.current) return

      setAirReadings(body.readings || [])
      setAirStation(body.station || '')
      setAirStationDistance(body.distance_km ?? null)
      setAirMessage(body.message || `${body.stored || 0} readings saved.`)

      try {
        const historyResponse = await fetch(
          `${API}/api/readings?start=-7d&location=${encodeURIComponent(body.station || '')}`,
        )
        if (historyResponse.ok) {
          const historyBody = await historyResponse.json()
          if (requestId !== locationRequestRef.current) return
          const points = (historyBody.readings || [])
            .filter((row: Record<string, string>) =>
              row._measurement === 'air_quality' &&
              row._field === 'pm25' &&
              Number.isFinite(Number(row._value)),
            )
            .map((row: Record<string, string>) => ({
              time: row._time,
              value: Number(row._value),
            }))
            .filter((item: TrendPoint) => Boolean(item.time))
            .sort((a: TrendPoint, b: TrendPoint) => Date.parse(a.time) - Date.parse(b.time))
          setTrendPoints(points.slice(-24))
        }
      } catch {
        if (requestId === locationRequestRef.current) setTrendPoints([])
      }
    } catch (error) {
      if (requestId === locationRequestRef.current) {
        setAirMessage(error instanceof Error ? error.message : 'Could not load air readings.')
      }
    } finally {
      if (requestId === locationRequestRef.current) setAirLoading(false)
    }
  }

  async function loadAreaStations(
    point: Coordinates | null = coordinates,
    requestId = locationRequestRef.current,
  ) {
    if (!point) {
      setAreaMessage('Choose a location first.')
      return
    }
    setAreaLoading(true)
    setAreaMessage('Loading nearby monitoring stations...')
    try {
      const params = new URLSearchParams({
        latitude: String(point.latitude),
        longitude: String(point.longitude),
        radius: areaRadius,
      })
      const response = await fetch(`${API}/api/openaq/area?${params}`)
      const body = await response.json()
      if (!response.ok) throw new Error(body.detail || 'Could not load stations.')
      if (requestId !== locationRequestRef.current) return
      const stations: MapStation[] = body.stations || []
      setAreaStations(stations)
      setAreaMessage(
        stations.length
          ? `${stations.length} monitoring stations found.`
          : 'No monitoring stations found in this area.',
      )
    } catch (error) {
      if (requestId === locationRequestRef.current) {
        setAreaMessage(error instanceof Error ? error.message : 'Could not load stations.')
      }
    } finally {
      if (requestId === locationRequestRef.current) setAreaLoading(false)
    }
  }

  async function lookupTripPlace(query: string): Promise<TripPlace> {
    return geocodePlace(query)
  }

  async function planTrip(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!tripFrom.trim() || !tripTo.trim()) {
      setTripMessage('Enter both starting point and destination.')
      return
    }

    setTripLoading(true)
    setTripMessage('Finding route options...')
    setTripRoutes([])
    setRouteAirSummary([])

    try {
      const [start, end] = await Promise.all([
        lookupTripPlace(tripFrom.trim()),
        lookupTripPlace(tripTo.trim()),
      ])

      const params = new URLSearchParams({
        from_latitude: String(start.latitude),
        from_longitude: String(start.longitude),
        to_latitude: String(end.latitude),
        to_longitude: String(end.longitude),
      })

      const response = await fetch(`${API}/api/routes?${params}`)
      const body = await response.json()
      if (!response.ok || !body.routes?.length) {
        throw new Error(body.detail || 'No route found between these locations.')
      }

      // Sort genuine alternatives by travel time before assigning route IDs.
      // This keeps route IDs consistent across the map and pollution samples.
      const routes: MapRoute[] = [...body.routes]
        .sort(
          (a: { duration: number }, b: { duration: number }) =>
            a.duration - b.duration,
        )
        .map(
          (route: {
            distance: number
            duration: number
            geometry: { coordinates: [number, number][] }
          }, id: number) => ({
            id,
            distance: route.distance,
            duration: route.duration,
            coordinates: route.geometry.coordinates,
          }),
        )

      setTripStart(start)
      setTripEnd(end)
      setTripRoutes(routes)
      // Select the fastest route by default; routes are already sorted by duration.
      setSelectedRoute(routes[0]?.id ?? null)
      setMapCenter(start)
      setTripMessage('Routes found. Checking nearby air-quality measurements...')

      const samples = routes.flatMap((route) =>
        [0.1, 0.3, 0.5, 0.7, 0.9].map((fraction) => {
          const index = Math.min(
            route.coordinates.length - 1,
            Math.round((route.coordinates.length - 1) * fraction),
          )
          const [longitude, latitude] = route.coordinates[index]
          return { route_index: route.id, latitude, longitude }
        }),
      )

      try {
        const airResponse = await fetch(`${API}/api/openaq/route-readings`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ samples }),
        })
        const airBody = await airResponse.json()

        if (airResponse.ok) {
          const summaries: RouteAirSummary[] = airBody.routes || []
          setRouteAirSummary(summaries)

          const routeStations: MapStation[] = (airBody.samples || [])
            .filter((sample: {
              station: string | null
              latitude: number | null
              longitude: number | null
              pm25: number | null
            }) =>
              sample.station &&
              sample.latitude !== null &&
              sample.longitude !== null &&
              sample.pm25 !== null,
            )
            .map((sample: {
              station: string
              latitude: number
              longitude: number
              distance_km: number
              pm25: number
              units: string | null
            }) => ({
              station: sample.station,
              latitude: sample.latitude,
              longitude: sample.longitude,
              distance_km: sample.distance_km,
              readings: [{
                parameter: 'pm25',
                units: sample.units,
                value: sample.pm25,
                datetime: null,
              }],
            }))

          setAreaStations((current) => [
            ...new Map(
              [...current, ...routeStations].map((station) => [station.station, station]),
            ).values(),
          ])

          const comparable = summaries.filter(
            (item) => item.measured_count >= 2 && item.mean_pm25 !== null,
          )

          // Keep the fastest route selected. Pollution remains a comparison
          // signal and does not override the user's travel-time preference.
          const fastest = routes[0]

          if (comparable.length >= 2) {
            const cleaner = [...comparable].sort(
              (a, b) => (a.mean_pm25 ?? Infinity) - (b.mean_pm25 ?? Infinity),
            )[0]

            setSelectedRoute(fastest.id)
            setTripMessage(
              `Fastest route selected: Route ${fastest.id + 1} (${Math.round(fastest.duration / 60)} min). Route ${cleaner.route_index + 1} has lower average PM2.5 at sampled monitoring stations. You can select either route to compare travel time and pollution.`,
            )
          } else {
            setSelectedRoute(fastest.id)
            setTripMessage(
              `Fastest route selected: Route ${fastest.id + 1} (${Math.round(fastest.duration / 60)} min). There is insufficient monitoring coverage to compare pollution reliably.`,
            )
          }
        } else {
          setTripMessage('Routes found, but route pollution measurements are unavailable.')
        }
      } catch {
        setTripMessage('Routes found, but route pollution measurements are unavailable.')
      }
    } catch (error) {
      setTripMessage(error instanceof Error ? error.message : 'Could not plan this trip.')
    } finally {
      setTripLoading(false)
    }
  }

  async function loadForecast() {
    setForecastLoading(true)
    setForecastData(null)
    setForecastMessage('Checking station data and generating GRU forecast...')
    try {
      const response = await fetch(`${API}/api/forecast/gru-24h/automatic`)
      const body = await response.json().catch(() => ({}))
      if (!response.ok) {
        throw new Error(
          typeof body.detail === 'string'
            ? body.detail
            : 'Forecast request failed (HTTP ' + response.status + ').',
        )
      }
      if (!Array.isArray(body.forecast) || body.forecast.length !== 8) {
        throw new Error('The GRU service returned an incomplete forecast.')
      }
      setForecastData(body)
      setForecastMessage('Forecast loaded. Check the data-quality warning before interpreting it.')
    } catch (error) {
      setForecastData(null)
      setForecastMessage(error instanceof Error ? error.message : 'Forecast unavailable.')
    } finally {
      setForecastLoading(false)
    }
  }

  function weatherCodeLabel(code: number) {
    if (code === 0) return 'Clear sky'
    if ([1, 2].includes(code)) return 'Partly cloudy'
    if (code === 3) return 'Overcast'
    if ([45, 48].includes(code)) return 'Fog'
    if ([51, 53, 55, 56, 57].includes(code)) return 'Drizzle'
    if ([61, 63, 65, 66, 67, 80, 81, 82].includes(code)) return 'Rain'
    if ([71, 73, 75, 77, 85, 86].includes(code)) return 'Snow'
    if ([95, 96, 99].includes(code)) return 'Thunderstorm'
    return 'Weather conditions'
  }

  function toIsoDate(date: Date) {
    return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
  }

  async function loadWeatherOutlook(point: Coordinates | null = coordinates) {
    if (!point) {
      setWeatherOutlookMessage('Choose a location before loading the weather outlook.')
      return
    }
    setWeatherOutlookLoading(true)
    setWeatherOutlookMessage('Loading hourly forecast and historical weather...')
    try {
      const forecastParams = new URLSearchParams({
        latitude: String(point.latitude),
        longitude: String(point.longitude),
        hourly: 'temperature_2m,precipitation_probability,relative_humidity_2m,wind_speed_10m,uv_index,weather_code',
        daily: 'weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum',
        forecast_days: '7',
        timezone: 'auto',
      })
      const forecastResponse = await fetch(`https://api.open-meteo.com/v1/forecast?${forecastParams}`)
      if (!forecastResponse.ok) throw new Error('Weather forecast service is unavailable.')
      const forecastBody = await forecastResponse.json()
      const hourly = forecastBody.hourly
      if (!hourly?.time?.length) throw new Error('No hourly forecast data was returned.')
      const now = Date.now()
      const hours: WeatherHour[] = hourly.time
        .map((time: string, index: number) => ({
          time,
          temperature: Number(hourly.temperature_2m[index]),
          precipitation: Number(hourly.precipitation_probability[index] ?? 0),
          humidity: Number(hourly.relative_humidity_2m[index] ?? 0),
          wind: Number(hourly.wind_speed_10m[index] ?? 0),
          uv: Number(hourly.uv_index[index] ?? 0),
          code: Number(hourly.weather_code[index] ?? -1),
        }))
        .filter((item: WeatherHour) => Date.parse(item.time) >= now)
        .slice(0, 24)
      setWeatherHours(hours)

      const end = new Date()
      end.setDate(end.getDate() - 5)
      const start = new Date(end)
      start.setDate(start.getDate() - (Number(archivePeriod) - 1))
      const archiveParams = new URLSearchParams({
        latitude: String(point.latitude),
        longitude: String(point.longitude),
        start_date: toIsoDate(start),
        end_date: toIsoDate(end),
        daily: 'temperature_2m_max,temperature_2m_min,precipitation_sum',
        timezone: 'auto',
      })
      const archiveResponse = await fetch(`https://archive-api.open-meteo.com/v1/archive?${archiveParams}`)
      if (archiveResponse.ok) {
        const archiveBody = await archiveResponse.json()
        const daily = archiveBody.daily
        const archive: WeatherArchivePoint[] = (daily?.time || []).map((date: string, index: number) => ({
          date,
          max: Number(daily.temperature_2m_max[index]),
          min: Number(daily.temperature_2m_min[index]),
          precipitation: Number(daily.precipitation_sum[index] ?? 0),
        })).filter((item: WeatherArchivePoint) => Number.isFinite(item.max) && Number.isFinite(item.min))
        setWeatherArchive(archive)
      } else {
        setWeatherArchive([])
      }
      setWeatherOutlookMessage('Forecast and historical weather updated. Source: Open-Meteo.')
    } catch (error) {
      setWeatherOutlookMessage(error instanceof Error ? error.message : 'Could not load weather outlook.')
    } finally {
      setWeatherOutlookLoading(false)
    }
  }

  function displayTemperature(value: number) {
    return temperatureUnit === 'C' ? `${Math.round(value)}°` : `${Math.round((value * 9) / 5 + 32)}°`
  }

  async function loadWeather(
    point: Coordinates | null = coordinates,
    requestId = locationRequestRef.current,
  ) {
    if (!point) {
      setWeatherMessage('Choose a location first.')
      return
    }
    setWeatherLoading(true)
    setWeatherMessage('Loading weather...')
    try {
      const params = new URLSearchParams({
        latitude: String(point.latitude),
        longitude: String(point.longitude),
      })
      const response = await fetch(`${API}/api/weather?${params}`)
      const body = await response.json()
      if (!response.ok) throw new Error(body.detail || 'Could not load weather.')
      if (requestId !== locationRequestRef.current) return
      setWeather(body)
      setWeatherMessage(`${body.stored || 0} weather readings saved.`)
    } catch (error) {
      if (requestId === locationRequestRef.current) {
        setWeatherMessage(error instanceof Error ? error.message : 'Weather unavailable.')
      }
    } finally {
      if (requestId === locationRequestRef.current) setWeatherLoading(false)
    }
  }

  function saveExposureRecord() {
    if (!tripStart || !tripEnd || selectedRoute === null) return
    const summary = routeAirSummary.find((item) => item.route_index === selectedRoute)
    const route = tripRoutes.find((item) => item.id === selectedRoute)
    const record: ExposureRecord = {
      date: new Date().toLocaleString(),
      from: tripStart.label,
      to: tripEnd.label,
      pm25: summary?.mean_pm25 ?? null,
      route: route ? `${(route.distance / 1000).toFixed(1)} km` : 'Unknown',
    }
    setExposureHistory((previous) => [record, ...previous].slice(0, 50))
    setTripMessage('Trip added to your local exposure history.')
  }

  function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const age = profileAge.trim()
    if (age && (!Number.isInteger(Number(age)) || Number(age) < 1 || Number(age) > 120)) {
      setAlertMessage('Enter a valid age between 1 and 120, or leave it blank.')
      return
    }
    localStorage.setItem('airsense-profile-name', profileName.trim())
    localStorage.setItem('airsense-profile-age', age)
    localStorage.setItem('airsense-health-conditions', healthConditions.trim())
    localStorage.setItem('airsense-health', healthSensitivity)
    localStorage.setItem('airsense-category', healthCategory)
    setProfileName(profileName.trim())
    setHealthConditions(healthConditions.trim())
    setProfileSaved(true)
    setAlertMessage('Profile saved on this device.')
  }

  async function enableBrowserNotifications() {
    if (!('Notification' in window)) {
      setAlertMessage('Browser notifications are not supported by this browser.')
      return
    }
    try {
      const permission = await Notification.requestPermission()
      if (permission === 'granted') {
        setNotificationsEnabled(true)
        setAlertMessage('Browser notifications are allowed. AirSense will notify when a fresh PM2.5 reading crosses your selected threshold.')
        new Notification('AirSense alerts enabled', {
          body: 'You will receive an alert when a fresh PM2.5 reading exceeds your selected concentration threshold.',
        })
      } else {
        setNotificationsEnabled(false)
        setAlertMessage('Notification permission was not granted. In-dashboard alerts can still be viewed while the app is open.')
      }
    } catch {
      setAlertMessage('Could not request browser notification permission.')
    }
  }

  function openMapFullscreen() {
    const mapPanel = document.getElementById('map')
    mapPanel?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    if (mapPanel?.requestFullscreen) {
      void mapPanel.requestFullscreen().catch(() => setMapFallbackExpanded(true))
    } else {
      setMapFallbackExpanded(true)
    }
  }

  function closeMapFullscreen() {
    if (document.fullscreenElement) void document.exitFullscreen()
    setMapFallbackExpanded(false)
  }

  const pm25Reading = airReadings.find(
    (reading) => reading.parameter.toLowerCase() === 'pm25',
  )

  const baseOutdoorGuidance = !pm25Reading
    ? {
        title: 'Waiting for a PM2.5 reading',
        message: 'Load nearby air readings to get a local outdoor activity suggestion.',
        level: 'waiting',
      }
    : pm25Reading.value >= 75
      ? {
          title: 'High PM2.5 snapshot',
          message: 'Avoid strenuous outdoor activity if possible. Sensitive groups should take extra care.',
          level: 'high',
        }
      : pm25Reading.value >= 35
        ? {
            title: 'Elevated PM2.5 snapshot',
            message: 'Consider shorter and less intense outdoor activity.',
            level: 'moderate',
          }
        : {
            title: 'Lower PM2.5 snapshot',
            message: 'This single reading is lower. Conditions can change; check official local AQI.',
            level: 'low',
          }

  const profileAdvice = healthCategory === 'asthmatic'
    ? ' Because your profile indicates respiratory sensitivity, consider reducing prolonged outdoor exertion and follow your clinician’s existing advice.'
    : healthCategory === 'elderly'
      ? ' Your selected profile is in an age-sensitive group; consider shorter outdoor exposure when pollution is elevated.'
      : healthCategory === 'child'
        ? ' For a child profile, consider limiting prolonged outdoor exertion when pollution is elevated.'
        : healthSensitivity === 'high'
          ? ' Your high sensitivity setting recommends taking extra care when pollution is elevated.'
          : healthSensitivity === 'low'
            ? ' Your low sensitivity setting is noted; continue checking conditions as they change.'
            : healthConditions.trim()
              ? ' You have added health information to your profile; consider following your existing healthcare guidance when air quality is poor.'
              : ''

  const outdoorGuidance = {
    ...baseOutdoorGuidance,
    message: `${baseOutdoorGuidance.message}${profileAdvice}`,
  }

  const pm25AlertActive = Boolean(
    notificationsEnabled &&
    pm25Reading &&
    Number.isFinite(pm25Reading.value) &&
    pm25Reading.value >= Number(notificationThreshold),
  )

  useEffect(() => {
    if (!pm25AlertActive || !pm25Reading) {
      lastPm25AlertRef.current = ''
      localStorage.removeItem('airsense-last-pm25-alert')
      return
    }

    const alertKey = `${airStation}|${pm25Reading.datetime || 'no-time'}|${pm25Reading.value}|${notificationThreshold}`
    if (lastPm25AlertRef.current === alertKey) return
    lastPm25AlertRef.current = alertKey
    localStorage.setItem('airsense-last-pm25-alert', alertKey)

    const message = `PM2.5 is ${pm25Reading.value.toFixed(1)} ${pm25Reading.units || 'µg/m³'} at ${airStation || location}.`
    setAlertMessage(message)

    if ('Notification' in window && Notification.permission === 'granted') {
      new Notification('AirSense PM2.5 concentration alert', {
        body: `${message} This is a pollutant concentration alert, not a composite AQI alert.`,
      })
    }
  }, [pm25AlertActive, pm25Reading?.value, pm25Reading?.datetime, pm25Reading?.units, airStation, location, notificationThreshold])


  const comparableRoutes = routeAirSummary.filter(
    (route) => route.measured_count >= 2 && route.mean_pm25 !== null,
  )
  const recommendedRouteId = comparableRoutes.length >= 2
    ? [...comparableRoutes].sort(
        (a, b) => (a.mean_pm25 ?? Infinity) - (b.mean_pm25 ?? Infinity),
      )[0].route_index
    : tripRoutes.length
      ? [...tripRoutes].sort((a, b) => a.duration - b.duration)[0].id
      : null

  const fastestRouteId = tripRoutes.length
    ? [...tripRoutes].sort((a, b) => a.duration - b.duration)[0].id
    : null

  const displayedTripRoutes = [...tripRoutes].sort(
  (a, b) => a.duration - b.duration,
)

  const mapDisplayCenter = mapCenter || coordinates
  const fullMapUrl = mapDisplayCenter
    ? `https://www.openstreetmap.org/?mlat=${mapDisplayCenter.latitude}&mlon=${mapDisplayCenter.longitude}#map=13/${mapDisplayCenter.latitude}/${mapDisplayCenter.longitude}`
    : 'https://www.openstreetmap.org/'

  const dateLabel = new Intl.DateTimeFormat('en-IN', {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
  }).format(new Date())

  const trendChart = trendPoints.length > 1
    ? trendPoints.map((point, index) => {
        const values = trendPoints.map((item) => item.value)
        const min = Math.min(...values)
        const max = Math.max(...values)
        const spread = max - min || 1
        const x = 24 + (index / (trendPoints.length - 1)) * 592
        const y = 150 - ((point.value - min) / spread) * 112
        return `${x},${y}`
      }).join(' ')
    : ''

  if (!isAuthenticated) {
    return (
      <main className="login-screen">
        <section className="login-card" aria-labelledby="login-heading">
          <div className="login-brand">
            <span className="brand-mark">A</span>
            <span>AirSense</span>
          </div>
          <p className="eyebrow">ENVIRONMENTAL INTELLIGENCE</p>
          <h1 id="login-heading">Welcome back</h1>
          <p className="login-description">
            Sign in to open your air-quality and smart mobility dashboard.
          </p>
          <form className="login-form" onSubmit={handleLogin}>
            <label htmlFor="login-user-id">Login ID</label>
            <input
              id="login-user-id"
              autoComplete="username"
              value={loginUserId}
              onChange={(event) => setLoginUserId(event.target.value)}
              placeholder="Enter your login ID"
            />
            <label htmlFor="login-password">Password</label>
            <input
              id="login-password"
              type="password"
              autoComplete="current-password"
              value={loginPassword}
              onChange={(event) => setLoginPassword(event.target.value)}
              placeholder="Enter your password"
            />
            {loginMessage && <p className="location-message">{loginMessage}</p>}
            <button className="button button-dark" type="submit">Sign in</button>
          </form>
          <p className="login-demo-note">
            Demo sign-in only. This screen is not production authentication.
          </p>
        </section>
      </main>
    )
  }

  return (
    <div className={`app-shell airsense-redesign ${theme === 'dark' ? 'dark-theme' : ''} ${mobileNavOpen ? 'mobile-nav-open' : ''}`}>
      <aside className="sidebar">
        <a className="brand" href="#overview">
          <span className="brand-mark">A</span>
          <span>AirSense</span>
        </a>

        <div className="sidebar-label">WORKSPACE</div>
        <nav className="side-nav" aria-label="Main navigation">
          {[
            ['overview', 'Overview', '⌂'],
            ['weather', 'Weather', '☀'],
            ['map', 'Maps', '⌖'],
            ['trends', 'Historical trends', '⌁'],
            ['forecast', 'AI predictions', '◷'],
            ['route-planner', 'Route planner', '⇢'],
            ['notifications', 'Alerts', '♧'],
            ['profile', 'Profile & settings', '⚙'],
          ].map(([id, label, icon]) => (
            <button
              key={id}
              type="button"
              className={`nav-item ${activeSection === id ? 'active' : ''}`}
              aria-current={activeSection === id ? 'page' : undefined}
              onClick={() => {
                setActiveSection(id)
                setMobileNavOpen(false)
              }}
            >
              <span className="nav-icon" aria-hidden="true">{icon}</span>
              <span>{label}</span>
            </button>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <div className="sidebar-card">
            <span className="sidebar-card-icon">✳</span>
            <strong>Your environment, at a glance</strong>
            <p>Air quality insights and smarter mobility.</p>
          </div>
          <button className="button button-outline" onClick={handleSignOut}>
            Sign out
          </button>
        </div>
      </aside>

      <main className="main-area" id="overview">
        <header className="topbar">
          <div className="topbar-title-group">
            <button
              className="mobile-menu-toggle"
              type="button"
              aria-label={mobileNavOpen ? 'Close navigation' : 'Open navigation'}
              aria-expanded={mobileNavOpen}
              onClick={() => setMobileNavOpen((open) => !open)}
            >
              {mobileNavOpen ? '×' : '☰'}
            </button>
            <div>
              <p className="eyebrow">AIRSENSE · ENVIRONMENTAL INTELLIGENCE</p>
              <h1>{{ overview: 'Overview', weather: 'Weather', map: 'Air quality maps', trends: 'Historical trends', forecast: 'AI predictions', 'route-planner': 'Smart route planner', notifications: 'Alerts & notifications', profile: 'Profile & settings' }[activeSection] || 'AirSense'}</h1>
              <p>{dateLabel} · Welcome, {signedInUser}</p>
            </div>
          </div>
          <div className="topbar-actions">
            <span className={`service-pill ${apiState}`}><i /> API {apiState}</span>
            <button
              className="button button-outline theme-toggle"
              type="button"
              onClick={() => setTheme(theme === 'light' ? 'dark' : 'light')}
            >
              {theme === 'light' ? '◐ Dark' : '☼ Light'}
            </button>
          </div>
        </header>

        <div className="dashboard-content">
          {activeSection === 'overview' && (
            <>
          <section className="welcome-row">
            <div>
              <p className="eyebrow">YOUR CURRENT LOCATION</p>
              <h2>{location}</h2>
              <p>Monitor pollution, weather and route conditions.</p>
            </div>
            <div className="location-actions">
              {gpsStatus === 'active' ? (
                <button className="button button-outline" onClick={stopLiveTracking}>
                  Stop live tracking
                </button>
              ) : (
                <button
                  className="button button-outline"
                  onClick={startLiveTracking}
                  disabled={gpsStatus === 'locating'}
                >
                  {gpsStatus === 'locating' ? 'Finding location...' : 'Start live tracking'}
                </button>
              )}
            </div>
            {gpsMessage && (
              <p className="location-message" role="status" aria-live="polite">
                {gpsMessage}
              </p>
            )}
          </section>

          <section className="panel location-panel">
            <form className="location-form" onSubmit={saveLocation}>
              <label htmlFor="location-input">Search location</label>
              <div className="location-input-row">
                <input
                  id="location-input"
                  value={locationInput}
                  onChange={(event) => setLocationInput(event.target.value)}
                  placeholder="Enter city, area or landmark"
                />
                <button className="button button-dark" type="submit">Find location</button>
              </div>
            </form>
            <div className="quick-cities">
              {['Pune, Maharashtra', 'Mumbai, Maharashtra', 'Delhi, India', 'Bengaluru, India'].map((city) => (
                <button key={city} onClick={() => void selectCity(city)}>
                  {city}
                </button>
              ))}
            </div>
            {locationMessage && <p className="location-message">{locationMessage}</p>}
          </section>

          <section className="metric-grid" id="air-quality">
            <article className="metric-card air-card">
              <p className="eyebrow">PM2.5</p>
              <h2>{pm25Reading ? pm25Reading.value.toFixed(1) : '--'}</h2>
              <p>{pm25Reading?.units || 'µg/m³'}</p>
              <span>{airStation || 'No monitoring station loaded'}</span>
            </article>
            <article className="metric-card">
              <p className="eyebrow">MONITORING STATION</p>
              <h2>{airStationDistance !== null ? `${airStationDistance.toFixed(1)} km` : '--'}</h2>
              <p>Distance from selected location</p>
            </article>
            <article className="metric-card">
              <p className="eyebrow">TEMPERATURE</p>
              <h2>{weather?.temperature_c !== null && weather?.temperature_c !== undefined ? `${weather.temperature_c.toFixed(1)}°` : '--'}</h2>
              <p>{weather?.description || 'Weather not loaded'}</p>
            </article>
            <article className="metric-card">
              <p className="eyebrow">HUMIDITY</p>
              <h2>{weather?.humidity_pct !== null && weather?.humidity_pct !== undefined ? `${weather.humidity_pct}%` : '--'}</h2>
              <p>Relative humidity</p>
            </article>
          </section>

          <section className="panel" id="guidance">
            <div className="panel-heading">
              <div>
                <p className="eyebrow">OUTDOOR GUIDANCE</p>
                <h2>{outdoorGuidance.title}</h2>
              </div>
              <span className={`panel-chip ${outdoorGuidance.level}`}>
                {outdoorGuidance.level.toUpperCase()}
              </span>
            </div>
            <p>{outdoorGuidance.message}</p>
            <div className="button-row">
              <button className="button button-dark" onClick={() => void loadNearbyAir()} disabled={airLoading}>
                {airLoading ? 'Loading readings...' : 'Load nearby air quality'}
              </button>
              <button className="button button-outline" onClick={() => void loadWeather()} disabled={weatherLoading}>
                {weatherLoading ? 'Loading weather...' : 'Load weather'}
              </button>
            </div>
            {airMessage && <p className="location-message">{airMessage}</p>}
            {weatherMessage && <p className="location-message">{weatherMessage}</p>}
          </section>
            </>
          )}



{activeSection === 'overview' && coordinates && (
          <AQIHistoryForecast
            latitude={coordinates.latitude}
            longitude={coordinates.longitude}
            location={location}
          />
)}

{activeSection === 'trends' && (
          <>
          {coordinates && (
            <AQIHistoryForecast
              latitude={coordinates.latitude}
              longitude={coordinates.longitude}
              location={location}
            />
          )}

          <section className="panel trend-panel" id="trends">
            <div className="panel-heading">
              <div>
                <p className="eyebrow">RECENT HISTORY</p>
                <h2>PM2.5 trend · 7 days</h2>
              </div>
              <span className="panel-chip">{trendPoints.length} saved samples</span>
            </div>
            {trendPoints.length > 0 ? (
              <svg className="trend-chart" viewBox="0 0 640 180" role="img">
                {[38, 94, 150].map((y) => (
                  <line key={y} x1="24" x2="616" y1={y} y2={y} className="chart-grid-line" />
                ))}
                {trendPoints.length > 1 && (
                  <polyline points={trendChart} className="chart-line" />
                )}
                {trendPoints.map((point, index) => {
                  const values = trendPoints.map((item) => item.value)
                  const min = Math.min(...values)
                  const spread = Math.max(...values) - min || 1
                  const x = trendPoints.length === 1 ? 320 : 24 + (index / (trendPoints.length - 1)) * 592
                  const y = trendPoints.length === 1 ? 94 : 150 - ((point.value - min) / spread) * 112
                  return (
                    <circle key={`${point.time}-${index}`} cx={x} cy={y} r="4" className="chart-point">
                      <title>{`${point.value.toFixed(1)} µg/m³`}</title>
                    </circle>
                  )
                })}
              </svg>
            ) : (
              <p className="trend-empty">Load nearby air readings to begin collecting PM2.5 history.</p>
            )}
            <p className="chart-footnote">
              Historical values are retrieved from InfluxDB. Sensor collection frequency may vary.
            </p>
          </section>
          </>
)}

{activeSection === 'forecast' && (
          <section className="panel trend-panel" id="forecast">
            <div className="panel-heading">
              <div>
                <p className="eyebrow">GRU PREDICTION MODEL</p>
                <h2>Delhi PM2.5 forecast · 3–24 hours</h2>
                <p className="chart-footnote">
                  GRU training station: R K Puram, Delhi – DPCC. This forecast uses Delhi station data only; it is separate from the selected city’s local air-quality readings.
                </p>
              </div>
              <button className="button button-dark" onClick={loadForecast} disabled={forecastLoading}>
                {forecastLoading ? 'Generating...' : 'Load GRU forecast'}
              </button>
            </div>
            {forecastData && (
              <>
                <p className="chart-footnote">Station: {forecastData.station}</p>
                
                
                
                <div className="forecast-chart-wrap">
                  <svg className="forecast-chart" viewBox="0 0 640 230" role="img" aria-label="GRU predicted PM2.5 over the next 24 hours">
                    {(() => {
                      const values = forecastData.forecast.map((point) => point.predicted_pm25)
                      const min = Math.min(...values)
                      const max = Math.max(...values)
                      const spread = max - min || 1
                      const points = forecastData.forecast.map((point, index) => {
                        const x = forecastData.forecast.length === 1
                          ? 320
                          : 36 + (index / (forecastData.forecast.length - 1)) * 568
                        const y = 164 - ((point.predicted_pm25 - min) / spread) * 112
                        return { ...point, x, y }
                      })
                      const line = points.map((point) => `${point.x},${point.y}`).join(' ')
                      return (
                        <>
                          {[52, 108, 164].map((y) => (
                            <line key={y} x1="36" x2="604" y1={y} y2={y} className="chart-grid-line" />
                          ))}
                          <polyline
                             points={line}
                             className="forecast-chart-line"
                             fill="none"
                             stroke="#2f8f70"
                             strokeWidth="3"
                             strokeLinecap="round"
                             strokeLinejoin="round"
                           />
                          {points.map((point) => (
                            <g key={point.hours_ahead}>
                              <circle cx={point.x} cy={point.y} r="5" className="forecast-chart-point">
                                <title>{`+${point.hours_ahead}h: ${point.predicted_pm25.toFixed(1)} ${forecastData.units}`}</title>
                              </circle>
                              <text x={point.x} y="194" textAnchor="middle" className="forecast-chart-label">+{point.hours_ahead}h</text>
                            </g>
                          ))}
                        </>
                      )
                    })()}
                  </svg>
                  <div className="forecast-chart-caption">
                    <span>Forecast horizon</span>
                    <strong>{forecastData.forecast.length} prediction points</strong>
                  </div>
                </div>
                {forecastData.unit_warning && (
                  <p className="chart-footnote">
                    Data quality warning: {forecastData.unit_warning}
                  </p>
                )}
                <p className="chart-footnote">
                  Predicted PM2.5 in {forecastData.units}. This output is a model demonstration, not a live measurement or official AQI prediction.
                </p>
              </>
            )}
            {!forecastData && !forecastLoading && (
              <p className="trend-empty">Load the GRU forecast to view predicted PM2.5 levels as a graph.</p>
            )}
            {forecastMessage && <p className="location-message">{forecastMessage}</p>}
          </section>
)}

{activeSection === 'weather' && (
          <section className="weather-page" id="weather">
            <div className="weather-toolbar">
              <div>
                <p className="eyebrow">WEATHER CENTRE</p>
                <h2>{location}</h2>
                <span>Local conditions, hourly outlook and historical weather</span>
              </div>
              <div className="weather-toolbar-actions">
                <button className="button button-outline" onClick={() => setTemperatureUnit(temperatureUnit === 'C' ? 'F' : 'C')}>
                  °{temperatureUnit} <span aria-hidden="true">⌄</span>
                </button>
                <button className="button button-dark" onClick={() => void loadWeatherOutlook()} disabled={weatherOutlookLoading}>
                  {weatherOutlookLoading ? 'Updating…' : 'Refresh forecast'}
                </button>
              </div>
            </div>

            <div className="weather-city-strip">
              <strong>Popular locations</strong>
              {['Pune, Maharashtra', 'Delhi, India', 'Mumbai, Maharashtra', 'Hyderabad, India', 'Bengaluru, India'].map((city) => (
                <button key={city} className={location.toLowerCase().includes(city.split(',')[0].toLowerCase()) ? 'selected' : ''} onClick={() => void selectCity(city)}>
                  {city.split(',')[0]}
                </button>
              ))}
            </div>

            <div className="weather-current-grid">
              <article className="weather-current-card">
                <div className="weather-current-copy">
                  <p className="eyebrow">CURRENT CONDITIONS</p>
                  <h3>{weather?.temperature_c !== null && weather?.temperature_c !== undefined ? displayTemperature(weather.temperature_c) : '--'}</h3>
                  <strong>{weather?.description || 'Current conditions'}</strong>
                  <span>{weather?.observed_at ? `Observed ${new Date(weather.observed_at).toLocaleString()}` : 'Load local weather to update current conditions'}</span>
                </div>
                <div className="weather-sun" aria-hidden="true">☀</div>
                <div className="weather-current-stats">
                  <span><b>Humidity</b>{weather?.humidity_pct ?? '--'}%</span>
                  <span><b>Wind</b>{weather?.wind_speed_m_s != null ? `${weather.wind_speed_m_s.toFixed(1)} m/s` : '--'}</span>
                  <span><b>Saved readings</b>{weather?.stored ?? 0}</span>
                </div>
              </article>
              <article className="weather-summary-card">
                <p className="eyebrow">TODAY AT A GLANCE</p>
                <div className="weather-summary-line"><span>Temperature now</span><strong>{weather?.temperature_c != null ? displayTemperature(weather.temperature_c) : '--'}</strong></div>
                <div className="weather-summary-line"><span>Humidity</span><strong>{weather?.humidity_pct ?? '--'}%</strong></div>
                <div className="weather-summary-line"><span>Wind speed</span><strong>{weather?.wind_speed_m_s != null ? `${weather.wind_speed_m_s.toFixed(1)} m/s` : '--'}</strong></div>
                <p className="chart-footnote">Current conditions are supplied by the connected backend. Hourly outlook and archive are supplied by Open-Meteo.</p>
              </article>
            </div>

            <section className="weather-panel">
              <div className="weather-panel-heading">
                <div><p className="eyebrow">NEXT 24 HOURS</p><h3>Hourly weather outlook</h3></div>
                <span className="panel-chip">{weatherHours.length ? `${weatherHours.length} forecast hours` : 'Awaiting forecast'}</span>
              </div>
              <div className="weather-metric-tabs" role="group" aria-label="Weather chart metric">
                {([
                  ['temperature', 'Temperature'],
                  ['precipitation', 'Precipitation'],
                  ['humidity', 'Humidity'],
                  ['wind', 'Wind'],
                ] as [WeatherMetric, string][]).map(([metric, label]) => (
                  <button key={metric} className={weatherMetric === metric ? 'active' : ''} onClick={() => setWeatherMetric(metric)}>{label}</button>
                ))}
              </div>
              {weatherHours.length ? (
                <>
                  <div className="weather-chart">
                    {weatherHours.map((hour, index) => {
                      const value = weatherMetric === 'temperature' ? hour.temperature : weatherMetric === 'precipitation' ? hour.precipitation : weatherMetric === 'humidity' ? hour.humidity : hour.wind
                      const values = weatherHours.map((item) => weatherMetric === 'temperature' ? item.temperature : weatherMetric === 'precipitation' ? item.precipitation : weatherMetric === 'humidity' ? item.humidity : item.wind)
                      const min = Math.min(...values)
                      const max = Math.max(...values)
                      const height = 16 + ((value - min) / (max - min || 1)) * 70
                      return <div className="weather-chart-column" key={hour.time} title={`${new Date(hour.time).toLocaleTimeString([], { hour: 'numeric' })}: ${value}`}>
                        <span className="weather-chart-value">{weatherMetric === 'temperature' ? displayTemperature(value) : `${Math.round(value)}${weatherMetric === 'precipitation' || weatherMetric === 'humidity' ? '%' : ''}`}</span>
                        <div className="weather-chart-track"><i style={{ height: `${height}%` }} /></div>
                        <small>{index % 3 === 0 ? new Date(hour.time).toLocaleTimeString([], { hour: 'numeric' }) : ''}</small>
                      </div>
                    })}
                  </div>
                  <div className="weather-hourly-list">
                    {weatherHours.filter((_, index) => index % 3 === 0).map((hour) => (
                      <article key={hour.time}>
                        <span>{new Date(hour.time).toLocaleTimeString([], { hour: 'numeric' })}</span>
                        <strong>{weatherCodeLabel(hour.code)}</strong>
                        <b>{displayTemperature(hour.temperature)}</b>
                        <span>💧 {hour.precipitation}%</span>
                        <span>☀ {Math.round(hour.uv)} UV</span>
                        <span>↝ {Math.round(hour.wind)} km/h</span>
                      </article>
                    ))}
                  </div>
                </>
              ) : (
                <div className="weather-empty-state"><strong>Hourly outlook is ready to load</strong><p>Choose a location, then refresh the forecast to retrieve the next 24 hours.</p><button className="button button-dark" onClick={() => void loadWeatherOutlook()} disabled={weatherOutlookLoading}>{weatherOutlookLoading ? 'Loading…' : 'Load hourly forecast'}</button></div>
              )}
            </section>

            <section className="weather-panel">
              <div className="weather-panel-heading">
                <div><p className="eyebrow">WEATHER HISTORY</p><h3>Historical weather</h3><p className="chart-footnote">Daily archive · excludes the most recent five days while observations are finalised.</p></div>
                <select aria-label="Historical period" value={archivePeriod} onChange={(event) => setArchivePeriod(event.target.value as '30' | '365')}>
                  <option value="365">Last 12 months</option>
                  <option value="30">Last 30 days</option>
                </select>
              </div>
              {weatherArchive.length ? (
                <>
                  <div className="weather-history-chart">
                    {weatherArchive.filter((_, index) => index % (archivePeriod === '365' ? 7 : 1) === 0).map((day) => (
                      <div key={day.date} title={`${day.date}: high ${day.max}°, low ${day.min}°`}><i style={{ bottom: `${Math.max(4, Math.min(92, ((day.min + 5) / 55) * 100))}%`, height: `${Math.max(8, Math.min(80, ((day.max - day.min) / 45) * 100))}%` }} /><small>{new Date(`${day.date}T12:00:00`).toLocaleDateString([], { month: 'short', day: 'numeric' })}</small></div>
                    ))}
                  </div>
                  <div className="weather-legend"><span><i className="high" /> Daily high</span><span><i className="low" /> Daily low</span><span>{weatherArchive.length} archived days</span></div>
                </>
              ) : (
                <div className="weather-empty-state"><strong>No historical archive loaded</strong><p>Load the weather outlook to retrieve verified daily observations for the selected period.</p><button className="button button-dark" onClick={() => void loadWeatherOutlook()} disabled={weatherOutlookLoading}>{weatherOutlookLoading ? 'Loading…' : 'Load historical weather'}</button></div>
              )}
            </section>
            {(weatherMessage || weatherOutlookMessage) && <p className="location-message">{[weatherMessage, weatherOutlookMessage].filter(Boolean).join(' · ')}</p>}
            <p className="chart-footnote">Weather forecast and archive data: Open-Meteo. This is meteorological information, not an air-quality forecast.</p>
          </section>
)}

{activeSection === 'route-planner' && (
          <section className="panel" id="route-planner">
            <div className="panel-heading">
              <div>
                <p className="eyebrow">SMART MOBILITY · MILESTONE 3</p>
                <h2>Pollution-aware route planner</h2>
              </div>
            </div>
            <form className="route-form" onSubmit={planTrip}>
              <label htmlFor="trip-from">Starting point</label>
              <input
                id="trip-from"
                value={tripFrom}
                onChange={(event) => setTripFrom(event.target.value)}
                placeholder="e.g. Pune Railway Station"
              />
              <label htmlFor="trip-to">Destination</label>
              <input
                id="trip-to"
                value={tripTo}
                onChange={(event) => setTripTo(event.target.value)}
                placeholder="e.g. Hinjawadi Phase 1, Pune"
              />
              <button className="button button-dark" type="submit" disabled={tripLoading}>
                {tripLoading ? 'Finding routes...' : 'Find and compare routes'}
              </button>
            </form>
            {tripMessage && <p className="location-message">{tripMessage}</p>}
            {tripStart && tripEnd && (
              <p className="trip-place-summary">
                <strong>From:</strong> {tripStart.label} → <strong>To:</strong> {tripEnd.label}
              </p>
            )}
            {displayedTripRoutes.map((route) => {
              const air = routeAirSummary.find((item) => item.route_index === route.id)
              const recommended = route.id === recommendedRouteId
              return (
                <article className="route-option" key={route.id}>
                  <div>
                    <strong>Route {route.id + 1}</strong>
                    {recommended && <span className="panel-chip">Recommended</span>}
                    {route.id === fastestRouteId && <span className="panel-chip">Fastest</span>}
                    <p>{(route.distance / 1000).toFixed(1)} km · {Math.round(route.duration / 60)} min</p>
                    <p>
                      {air?.mean_pm25 !== null && air?.mean_pm25 !== undefined
                        ? `Sampled average PM2.5: ${air.mean_pm25.toFixed(1)} µg/m³ (${air.measured_count} measurements)`
                        : 'Insufficient PM2.5 measurements'}
                    </p>
                  </div>
                  <button
                    type="button"
                    className="button button-outline"
                    aria-pressed={selectedRoute === route.id}
                    onClick={() => setSelectedRoute(route.id)}
                  >
                    {selectedRoute === route.id ? 'Selected' : 'Select route'}
                  </button>
                </article>
              )
            })}
            {tripRoutes.length > 0 && (
              <section className="panel map-panel route-map-panel" aria-label="Route map">
                <div className="panel-heading">
                  <div>
                    <p className="eyebrow">ROUTE VISUALISATION</p>
                    <h2>Compare routes on the map</h2>
                  </div>
                  <span className="panel-chip">{tripRoutes.length} route{tripRoutes.length === 1 ? '' : 's'} available</span>
                </div>
                <div id="route-map" className="route-map-container">
                  <MapCanvas
                    center={mapDisplayCenter || tripStart}
                    currentLocation={liveLocation}
                    stations={areaStations}
                    routes={tripRoutes}
                    selectedRoute={selectedRoute}
                    origin={tripStart}
                    destination={tripEnd}
                  />
                </div>
              </section>
            )}
            {selectedRoute !== null && tripRoutes.length > 0 && (
              <button className="button button-dark" onClick={saveExposureRecord}>
                Save trip to exposure history
              </button>
            )}
            <p className="chart-footnote">
              Route pollution comparison uses nearby monitoring stations at sampled route points. It is not a continuous road-level prediction. Alternative route availability depends on the routing service.
            </p>
          </section>
)}

{activeSection === 'map' && (
          <section className="panel map-panel" id="map-section">
            <div className="panel-heading">
              <div>
                <p className="eyebrow">GEOGRAPHIC VIEW</p>
                <h2>Air quality map</h2>
              </div>
              <div className="button-row">
                <button className="button button-outline" onClick={openMapFullscreen}>Fullscreen</button>
                {mapFallbackExpanded && (
                  <button className="button button-outline" onClick={closeMapFullscreen}>Close</button>
                )}
                <a className="button button-outline" href={fullMapUrl} target="_blank" rel="noreferrer">
                  OpenStreetMap
                </a>
              </div>
            </div>
            <section className="map-station-controls" aria-label="Nearby monitoring stations">
              <div className="panel-heading">
                <div>
                  <p className="eyebrow">NEARBY MONITORING NETWORK</p>
                  <h2>Monitoring stations</h2>
                </div>
              </div>
              <div className="form-row">
                <label htmlFor="area-radius">Search radius</label>
                <select
                  id="area-radius"
                  value={areaRadius}
                  onChange={(event) => setAreaRadius(event.target.value)}
                >
                  <option value="5000">5 km</option>
                  <option value="10000">10 km</option>
                  <option value="25000">25 km</option>
                </select>
                <button className="button button-dark" onClick={() => void loadAreaStations()} disabled={areaLoading}>
                  {areaLoading ? 'Searching...' : 'Load area stations'}
                </button>
              </div>
              {areaMessage && <p className="location-message">{areaMessage}</p>}
              {areaStations.map((station) => {
                const pm25 = station.readings.find((reading) => reading.parameter.toLowerCase() === 'pm25')
                return (
                  <div className="station-row" key={`${station.station}-${station.latitude}`}>
                    <div>
                      <strong>{station.station}</strong>
                      <small>
                        {station.distance_km} km away · {pm25 ? `PM2.5 ${pm25.value}` : 'No PM2.5 reading'}
                      </small>
                    </div>
                    <button
                      className="station-view"
                      onClick={() => setMapCenter({ latitude: station.latitude, longitude: station.longitude })}
                    >
                      Show on map
                    </button>
                  </div>
                )
              })}
            </section>
            <div
              id="map"
              className={mapFallbackExpanded || mapFullscreen ? 'map-expanded' : ''}
            >
              <MapCanvas
                center={mapDisplayCenter}
                currentLocation={liveLocation}
                stations={areaStations}
                routes={tripRoutes}
                selectedRoute={selectedRoute}
                origin={tripStart}
                destination={tripEnd}
              />
            </div>
          </section>
)}

{activeSection === 'profile' && (
          <section className="panel profile-settings-panel" id="profile">
            <div className="panel-heading">
              <div>
                <p className="eyebrow">PROFILE & SETTINGS</p>
                <h2>Your health and activity profile</h2>
                <p className="panel-intro">Use optional details to tailor AirSense guidance. This is not a medical assessment.</p>
              </div>
              <span className="panel-chip">Stored on this device</span>
            </div>

            <form className="profile-form" onSubmit={saveProfile}>
              <div className="profile-form-grid">
                <div>
                  <label htmlFor="profile-name">Full name</label>
                  <input
                    id="profile-name"
                    type="text"
                    value={profileName}
                    onChange={(event) => { setProfileName(event.target.value); setProfileSaved(false) }}
                    placeholder="Enter your name"
                    maxLength={80}
                    autoComplete="name"
                  />
                </div>
                <div>
                  <label htmlFor="profile-age">Age (optional)</label>
                  <input
                    id="profile-age"
                    type="number"
                    min="1"
                    max="120"
                    value={profileAge}
                    onChange={(event) => { setProfileAge(event.target.value); setProfileSaved(false) }}
                    placeholder="Enter age"
                  />
                </div>
                <div>
                  <label htmlFor="health-category">Profile category</label>
                  <select
                    id="health-category"
                    value={healthCategory}
                    onChange={(event) => { setHealthCategory(event.target.value); setProfileSaved(false) }}
                  >
                    <option value="general">General</option>
                    <option value="asthmatic">Asthma / respiratory sensitivity</option>
                    <option value="elderly">Older adult</option>
                    <option value="child">Child</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="health-sensitivity">Sensitivity level</label>
                  <select
                    id="health-sensitivity"
                    value={healthSensitivity}
                    onChange={(event) => { setHealthSensitivity(event.target.value); setProfileSaved(false) }}
                  >
                    <option value="low">Low</option>
                    <option value="medium">Medium</option>
                    <option value="high">High</option>
                  </select>
                </div>
              </div>
              <div>
                <label htmlFor="health-conditions">Health conditions (optional)</label>
                <textarea
                  id="health-conditions"
                  rows={3}
                  value={healthConditions}
                  onChange={(event) => { setHealthConditions(event.target.value); setProfileSaved(false) }}
                  placeholder="For example: asthma, respiratory sensitivity, heart condition"
                  maxLength={500}
                />
              </div>
              <div className="profile-actions">
                <button className="button button-dark" type="submit">Save profile</button>
                {profileSaved && <span className="profile-saved" role="status">Profile saved</span>}
              </div>
            </form>

            <div className="profile-preferences">
              <div>
                <h3>Appearance</h3>
                <p>Choose the dashboard theme.</p>
              </div>
              <button
                type="button"
                className="button button-outline"
                onClick={() => setTheme((current) => current === 'light' ? 'dark' : 'light')}
              >
                {theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
              </button>
            </div>
            <p className="chart-footnote">
              Privacy: profile and health information are saved in this browser’s local storage and are not sent to the AirSense backend. Entering health details is optional. AirSense provides general environmental guidance, not diagnosis or treatment.
            </p>
          </section>
)}

{activeSection === 'notifications' && (
          <section className="panel alerts-panel" id="notifications">
            <div className="panel-heading">
              <div>
                <p className="eyebrow">ALERT MANAGEMENT</p>
                <h2>Air quality alerts</h2>
                <p className="panel-intro">Monitor fresh PM2.5 readings and receive a warning when your selected concentration limit is crossed.</p>
              </div>
              <span className={`alert-status ${notificationsEnabled ? 'enabled' : ''}`}>
                {notificationsEnabled ? 'Monitoring enabled' : 'Monitoring paused'}
              </span>
            </div>

            <div className="alert-settings-grid">
              <div className="alert-setting-card">
                <strong>Current monitoring location</strong>
                <p>{location}</p>
                <strong>Nearest station</strong>
                <p>{airStation || 'No monitoring station selected'}</p>
              </div>
              <div className="alert-setting-card">
                <strong>Latest PM2.5 concentration</strong>
                <p>
                  {pm25Reading
                    ? `${pm25Reading.value.toFixed(1)} ${pm25Reading.units || 'µg/m³'}`
                    : 'No current PM2.5 reading available'}
                </p>
                <p>{pm25Reading?.datetime ? `Observed: ${new Date(pm25Reading.datetime).toLocaleString()}` : 'Load nearby readings to update this value.'}</p>
              </div>
            </div>

            {pm25AlertActive && pm25Reading && (
              <div className="alert-warning" role="alert">
                <strong>PM2.5 concentration threshold exceeded</strong>
                <p>{pm25Reading.value.toFixed(1)} {pm25Reading.units || 'µg/m³'} is at or above your selected limit of {notificationThreshold} µg/m³ for {airStation || location}. Consider reducing prolonged outdoor exertion, especially for sensitive groups.</p>
              </div>
            )}

            <div className="alert-setting-card">
              <label htmlFor="notification-threshold">PM2.5 concentration alert limit</label>
              <select
                id="notification-threshold"
                value={notificationThreshold}
                onChange={(event) => setNotificationThreshold(event.target.value)}
              >
                <option value="15">15 µg/m³</option>
                <option value="25">25 µg/m³</option>
                <option value="35">35 µg/m³</option>
                <option value="55">55 µg/m³</option>
                <option value="75">75 µg/m³</option>
                <option value="100">100 µg/m³</option>
                <option value="120">120 µg/m³</option>
              </select>
              <p>Alert triggers when a loaded PM2.5 reading meets or exceeds this concentration. This value is measured in µg/m³, not AQI points.</p>
            </div>

            <label className="alert-toggle-row">
              <input
                type="checkbox"
                checked={notificationsEnabled}
                onChange={(event) => {
                  setNotificationsEnabled(event.target.checked)
                  if (!event.target.checked) setAlertMessage('PM2.5 alert monitoring paused.')
                  else setAlertMessage('Monitoring enabled. Allow browser notifications below to receive desktop alerts.')
                }}
              />
              Enable PM2.5 threshold monitoring while AirSense is open
            </label>

            <div className="button-row">
              <button type="button" className="button button-dark" onClick={enableBrowserNotifications}>
                Allow browser notifications
              </button>
              <button type="button" className="button button-outline" onClick={() => void loadNearbyAir()} disabled={airLoading || !coordinates}>
                {airLoading ? 'Refreshing readings...' : 'Refresh air reading'}
              </button>
            </div>
            {alertMessage && <p className="trip-message" role="status">{alertMessage}</p>}

            <p className="chart-footnote">
              Browser notifications require permission and work only while this app is open and receiving updated readings. Server-side or background push notifications require a separate push service integration.
            </p>
          </section>
)}

{activeSection === 'route-planner' && (
          <section className="panel" id="exposure-history">
            <div className="panel-heading">
              <div>
                <p className="eyebrow">PERSONAL EXPOSURE</p>
                <h2>Travel exposure history</h2>
              </div>
              <span className="panel-chip">{exposureHistory.length} saved trips</span>
            </div>
            {exposureHistory.length === 0 ? (
              <p>No saved trips yet. Plan a route and select “Save trip to exposure history”.</p>
            ) : (
              exposureHistory.map((record, index) => (
                <article className="route-option" key={`${record.date}-${index}`}>
                  <div>
                    <strong>{record.from} → {record.to}</strong>
                    <p>{record.date} · {record.route}</p>
                    <p>
                      {record.pm25 !== null
                        ? `Sampled mean PM2.5: ${record.pm25.toFixed(1)} µg/m³`
                        : 'No comparable PM2.5 measurement recorded'}
                    </p>
                  </div>
                </article>
              ))
            )}
            {exposureHistory.length > 0 && (
              <button
                className="button button-outline"
                onClick={() => {
                  if (window.confirm('Clear all locally saved exposure history?')) {
                    setExposureHistory([])
                  }
                }}
              >
                Clear history
              </button>
            )}
            <p className="chart-footnote">
              Exposure history is stored in this browser only. It is not yet synced to a user account or backend database.
            </p>
          </section>
)}

{activeSection === 'overview' && (
          <section className="integration-banner">
            <div className="integration-symbol">↗</div>
            <div className="integration-content">
              <strong>Environmental data connections</strong>
              <p>Connection status for the current application services.</p>
              <div className="connection-list">
                <span className={`connection-status ${apiState}`}>
                  <i /> App API · {apiState}
                </span>
                <span className={`connection-status ${influxState}`}>
                  <i /> InfluxDB · {influxState}
                </span>
                <span className={`connection-status ${openaqConfigured ? 'online' : 'offline'}`}>
                  <i /> OpenAQ · {openaqConfigured ? 'configured' : 'not configured'}
                </span>
                <span className={`connection-status ${weatherConfigured ? 'online' : 'offline'}`}>
                  <i /> Weather · {weatherConfigured ? 'configured' : 'not configured'}
                </span>
              </div>
            </div>
          </section>
)}

          <footer className="page-footer redesign-footer">
            <span>AIRSENSE ENVIRONMENTAL DASHBOARD</span>
            <span>Local development preview · Air quality and smart mobility</span>
          </footer>
        </div>
      </main>
    </div>
  )
}

export default App