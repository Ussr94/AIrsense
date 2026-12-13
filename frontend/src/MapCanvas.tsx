import { useEffect } from 'react'
import {
  Circle,
  CircleMarker,
  MapContainer,
  Polyline,
  Popup,
  TileLayer,
  useMap,
} from 'react-leaflet'
import 'leaflet/dist/leaflet.css'

export type MapStation = {
  station: string
  latitude: number
  longitude: number
  distance_km: number
  readings: Array<{
    parameter: string
    units: string | null
    value: number
    datetime: string | null
  }>
}

export type MapRoute = {
  id: number
  distance: number
  duration: number
  coordinates: [number, number][]
}

type MapCenter = {
  latitude: number
  longitude: number
}

type LiveLocation = MapCenter & {
  accuracy: number
}

type MapCanvasProps = {
  center: MapCenter | null
  currentLocation: LiveLocation | null
  stations: MapStation[]
  routes: MapRoute[]
  selectedRoute: number | null
  origin: {
    label: string
    latitude: number
    longitude: number
  } | null
  destination: {
    label: string
    latitude: number
    longitude: number
  } | null
}

function MapUpdater({ center }: { center: [number, number] }) {
  const map = useMap()

  useEffect(() => {
    if (
      !Array.isArray(center) ||
      center.length < 2 ||
      !Number.isFinite(center[0]) ||
      !Number.isFinite(center[1])
    ) {
      return
    }

    map.setView(center, Math.max(map.getZoom(), 14), {
      animate: true,
    })
  }, [center[0], center[1], map])

  useEffect(() => {
    const element = map.getContainer()

    if (typeof ResizeObserver === 'undefined') {
      map.invalidateSize()
      return
    }

    const observer = new ResizeObserver(() => {
      map.invalidateSize()
    })

    observer.observe(element)
    map.invalidateSize()

    return () => observer.disconnect()
  }, [map])

  return null
}

function RouteBounds({
  routes,
  selectedRoute,
}: {
  routes: MapRoute[]
  selectedRoute: number | null
}) {
  const map = useMap()

  useEffect(() => {
    const route =
      routes.find((item) => item.id === selectedRoute) ?? routes[0]

    if (
      !route ||
      !Array.isArray(route.coordinates) ||
      route.coordinates.length < 2
    ) {
      return
    }

    const points = route.coordinates
      .filter(
        (point) =>
          Array.isArray(point) &&
          point.length >= 2 &&
          Number.isFinite(point[0]) &&
          Number.isFinite(point[1]),
      )
      .map(
        ([longitude, latitude]) =>
          [latitude, longitude] as [number, number],
      )

    if (points.length >= 2) {
      map.fitBounds(points, {
        padding: [40, 40],
        maxZoom: 13,
      })
    }
  }, [map, routes, selectedRoute])

  return null
}

export default function MapCanvas({
  center,
  currentLocation,
  stations,
  routes,
  selectedRoute,
  origin,
  destination,
}: MapCanvasProps) {
  const safeCenter: [number, number] =
    center &&
    Number.isFinite(center.latitude) &&
    Number.isFinite(center.longitude)
      ? [center.latitude, center.longitude]
      : [18.5204, 73.8567]

  const validLiveLocation =
    currentLocation &&
    Number.isFinite(currentLocation.latitude) &&
    Number.isFinite(currentLocation.longitude)

  // Sort routes by estimated travel time.
  const sortedRoutes = [...routes].sort(
    (a, b) => a.duration - b.duration,
  )

  const fastestRouteId = sortedRoutes[0]?.id

  return (
    <MapContainer
      className="map-canvas"
      center={safeCenter}
      zoom={11}
      scrollWheelZoom
      preferCanvas
    >
      <MapUpdater center={safeCenter} />
      <RouteBounds routes={routes} selectedRoute={selectedRoute} />

      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />

      {/* User's live GPS location */}
      {validLiveLocation && (
        <>
          <Circle
            center={[
              currentLocation.latitude,
              currentLocation.longitude,
            ]}
            radius={Math.max(0, currentLocation.accuracy)}
            pathOptions={{
              color: '#2878e5',
              weight: 1,
              fillColor: '#3988f5',
              fillOpacity: 0.12,
            }}
          />

          <CircleMarker
            center={[
              currentLocation.latitude,
              currentLocation.longitude,
            ]}
            radius={9}
            pathOptions={{
              color: '#ffffff',
              weight: 3,
              fillColor: '#1677ff',
              fillOpacity: 1,
            }}
          >
            <Popup>
              <strong>Your current location</strong>
              <br />
              Latitude: {currentLocation.latitude.toFixed(6)}
              <br />
              Longitude: {currentLocation.longitude.toFixed(6)}
              <br />
              Accuracy: ±{Math.round(currentLocation.accuracy)} metres
            </Popup>
          </CircleMarker>
        </>
      )}

      {/* Monitoring station markers */}
      {stations.map((station) => {
        const pm25 = station.readings?.find(
          (reading) => reading.parameter.toLowerCase() === 'pm25',
        )

        if (
          !Number.isFinite(station.latitude) ||
          !Number.isFinite(station.longitude)
        ) {
          return null
        }

        return (
          <CircleMarker
            key={`${station.station}-${station.latitude}-${station.longitude}`}
            center={[station.latitude, station.longitude]}
            radius={8}
            pathOptions={{
              color: '#ffffff',
              weight: 2,
              fillColor:
                pm25 && pm25.value >= 50
                  ? '#cf5548'
                  : pm25 && pm25.value >= 25
                    ? '#dfa63c'
                    : '#4b9b69',
              fillOpacity: 0.95,
            }}
          >
            <Popup>
              {station.station}
              <br />
              {station.distance_km} km from selected location
              <br />
              {pm25
                ? `PM2.5 ${pm25.value.toFixed(1)} ${pm25.units || 'µg/m³'}`
                : 'No PM2.5 value reported'}
            </Popup>
          </CircleMarker>
        )
      })}

      {/* Trip origin */}
      {origin &&
        Number.isFinite(origin.latitude) &&
        Number.isFinite(origin.longitude) && (
          <CircleMarker
            center={[origin.latitude, origin.longitude]}
            radius={9}
            pathOptions={{
              color: '#fff',
              weight: 3,
              fillColor: '#27775f',
              fillOpacity: 1,
            }}
          >
            <Popup>{`Trip A · ${origin.label}`}</Popup>
          </CircleMarker>
        )}

      {/* Trip destination */}
      {destination &&
        Number.isFinite(destination.latitude) &&
        Number.isFinite(destination.longitude) && (
          <CircleMarker
            center={[destination.latitude, destination.longitude]}
            radius={9}
            pathOptions={{
              color: '#fff',
              weight: 3,
              fillColor: '#5d66b1',
              fillOpacity: 1,
            }}
          >
            <Popup>{`Trip B · ${destination.label}`}</Popup>
          </CircleMarker>
        )}

      {/* Route overlays: fastest = green, alternatives = red */}
      {sortedRoutes.map((route, index) => {
        const positions = (route.coordinates || [])
          .filter(
            (point) =>
              Array.isArray(point) &&
              point.length >= 2 &&
              Number.isFinite(point[0]) &&
              Number.isFinite(point[1]),
          )
          .map(
            ([longitude, latitude]) =>
              [latitude, longitude] as [number, number],
          )

        if (positions.length < 2) return null

        const isFastest = route.id === fastestRouteId
        const isSelected = selectedRoute === route.id

        return (
          <Polyline
            key={route.id}
            positions={positions}
            pathOptions={{
              color: isFastest ? '#16a34a' : '#dc2626',
              weight: isSelected ? 8 : 5,
              opacity: isSelected ? 1 : 0.85,
              lineCap: 'round',
              lineJoin: 'round',
            }}
          >
            <Popup>
              <strong>
                {isFastest ? 'Fastest Route' : `Alternative Route ${index}`}
              </strong>
              <br />
              Distance: {(route.distance / 1000).toFixed(1)} km
              <br />
              Estimated time: {Math.round(route.duration / 60)} minutes
            </Popup>
          </Polyline>
        )
      })}
    </MapContainer>
  )
}