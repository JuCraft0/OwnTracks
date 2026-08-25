import { useEffect, useState, useRef } from "react";
import * as maplibregl from "maplibre-gl";
import { Map, MapControls, useMap } from "@/components/ui/map";
import { Button } from "@/components/ui/button";

function HeatmapLayer({ points }: { points: number[][] }) {
  const { map, isLoaded } = useMap();
  
  useEffect(() => {
    if (!map || !isLoaded || !points || points.length === 0) return;

    const sourceId = "locations-source";
    const layerId = "locations-heatmap";

    const geojsonData = {
      type: "FeatureCollection",
      features: points.map((p) => ({
        type: "Feature",
        geometry: {
          type: "Point",
          coordinates: [p[1], p[0]], // lon, lat
        },
        properties: {},
      })),
    };

    if (map.getSource(sourceId)) {
      (map.getSource(sourceId) as any).setData(geojsonData);
      // Ensure the layer still exists (sometimes styles replace layers)
      if (!map.getLayer(layerId)) {
        map.addLayer({
          id: layerId,
          type: "heatmap",
          source: sourceId,
          paint: {
            "heatmap-weight": 1,
            "heatmap-intensity": 1,
            "heatmap-color": [
              "interpolate",
              ["linear"],
              ["heatmap-density"],
              0, "rgba(33,102,172,0)",
              0.2, "rgb(103,169,207)",
              0.4, "rgb(209,229,240)",
              0.6, "rgb(253,219,199)",
              0.8, "rgb(239,138,98)",
              1, "rgb(178,24,43)"
            ],
            "heatmap-radius": 25,
            "heatmap-opacity": 0.8
          } as any,
        });
      }
    } else {
      map.addSource(sourceId, {
        type: "geojson",
        data: geojsonData as any,
      });

      map.addLayer({
        id: layerId,
        type: "heatmap",
        source: sourceId,
        paint: {
          "heatmap-weight": 1,
          "heatmap-intensity": 1,
          "heatmap-color": [
            "interpolate",
            ["linear"],
            ["heatmap-density"],
            0, "rgba(33,102,172,0)",
            0.2, "rgb(103,169,207)",
            0.4, "rgb(209,229,240)",
            0.6, "rgb(253,219,199)",
            0.8, "rgb(239,138,98)",
            1, "rgb(178,24,43)"
          ],
          "heatmap-radius": 25,
          "heatmap-opacity": 0.8
        } as any,
      });
    }
  }, [map, isLoaded, points]);

  const hasFittedRef = useRef(false);

  useEffect(() => {
    // Fit bounds on first load
    if (map && isLoaded && points.length > 0 && !hasFittedRef.current) {
      const bounds = new maplibregl.LngLatBounds(
        [points[0][1], points[0][0]],
        [points[0][1], points[0][0]]
      );
      for (const p of points) {
        bounds.extend([p[1], p[0]]);
      }
      
      // Don't zoom in too far if all points are at the exact same location
      map.fitBounds(bounds, { padding: 50, maxZoom: 16 });
      
      hasFittedRef.current = true;
    }
  }, [map, isLoaded, points]);

  return null;
}

export default function App() {
  const [points, setPoints] = useState<number[][]>([]);
  const [clients, setClients] = useState({ count: 0, list: [] });
  const [logs, setLogs] = useState([]);
  const [showLogs, setShowLogs] = useState(false);

  const loadData = async () => {
    try {
      const pRes = await fetch("/api/locations");
      const pData = await pRes.json();
      setPoints(pData.points || []);

      const cRes = await fetch("/api/clients");
      const cData = await cRes.json();
      setClients({ count: cData.count, list: cData.clients || [] });
    } catch (e) {
      console.error(e);
    }
  };

  const loadLogs = async () => {
    try {
      const lRes = await fetch("/api/log");
      const lData = await lRes.json();
      setLogs(lData.logs || []);
    } catch (e) {
      console.error(e);
    }
  };

  useEffect(() => {
    loadData();
    const intv = setInterval(() => {
      loadData();
    }, 60000);
    return () => clearInterval(intv);
  }, []);

  useEffect(() => {
    if (showLogs) {
      loadLogs();
      const intv = setInterval(() => {
        loadLogs();
      }, 60000);
      return () => clearInterval(intv);
    }
  }, [showLogs]);

  const mapStyle = {
    version: 8 as const,
    sources: {
      osm: {
        type: "raster" as const,
        tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
        tileSize: 256,
        attribution: "&copy; OpenStreetMap Contributors",
      },
    },
    layers: [
      {
        id: "osm",
        type: "raster" as const,
        source: "osm",
      },
    ],
  };

  return (
    <div className="h-screen w-screen relative overflow-hidden text-gray-900">
      <div className="absolute top-4 right-4 z-10 bg-white/95 p-3 rounded-lg shadow-lg text-sm font-medium border">
        Aktive Geräte (24h): <strong className="text-blue-600">{clients.count}</strong>
        {clients.count > 0 && (
          <div className="text-xs text-gray-600 mt-1 max-w-[200px] truncate" title={clients.list.map((c: any) => c.device_id).join(", ")}>
            {clients.list.map((c: any) => c.device_id).join(", ")}
          </div>
        )}
      </div>

      <div className="absolute bottom-6 left-6 z-10">
        <Button onClick={() => setShowLogs(!showLogs)} className="shadow-lg" variant="default">
          Logs {showLogs ? "ausblenden" : "anzeigen"}
        </Button>
      </div>

      {showLogs && (
        <div className="absolute bottom-0 left-0 w-full h-[300px] bg-white/95 backdrop-blur z-20 flex flex-col shadow-[0_-10px_15px_-3px_rgba(0,0,0,0.1)] border-t">
          <div className="p-3 bg-gray-50/90 border-b flex justify-between font-bold text-sm">
            <span>Standort-Verlauf (Letzte 100)</span>
            <button onClick={() => setShowLogs(false)} className="text-gray-500 hover:text-black cursor-pointer px-2">Schließen</button>
          </div>
          <div className="flex-1 overflow-y-auto p-4 text-sm space-y-3">
            {logs.length > 0 ? logs.map((l: any, i) => (
              <div key={i} className="border-b border-gray-100 pb-2 last:border-0 text-gray-700">
                <div className="font-semibold text-black">{new Date(l.timestamp).toLocaleString()} <span className="font-normal text-gray-500 ml-2">{l.device_id}</span></div>
                <div className="text-xs mt-1 font-mono text-gray-500">
                  Lat: {l.lat.toFixed(4)}, Lon: {l.lon.toFixed(4)} {l.batt !== null ? <span className="ml-2 bg-gray-100 px-1 rounded">🔋{l.batt}%</span> : ''}
                </div>
              </div>
            )) : (
              <div className="text-gray-500">Noch keine Logs vorhanden.</div>
            )}
          </div>
        </div>
      )}

      <Map
        viewport={{ center: [10.4515, 51.1657], zoom: 6 }}
        styles={{ light: mapStyle, dark: mapStyle }}
        theme="light"
      >
        <MapControls />
        <HeatmapLayer points={points} />
      </Map>
    </div>
  );
}
