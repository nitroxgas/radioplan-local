import { useEffect, useImperativeHandle, useRef, forwardRef } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import type { BaseMapId, CombinedCoverageSource, LinkRecord, ProfilePoint, SiteRecord } from "../types";
import { fadeMarginColor, groupColor } from "../lib/rfUnits";

export interface MapViewHandle {
  flyTo: (lat: number, lon: number, zoom?: number) => void;
  fitBounds: (bounds: { north: number; south: number; east: number; west: number }) => void;
  captureSnapshot: () => string | null;
  getMap: () => maplibregl.Map | null;
}

interface ActiveLinkLine {
  txLat: number;
  txLon: number;
  rxLat: number;
  rxLon: number;
  fadeMarginDb?: number;
}

interface MapViewProps {
  baseMap: BaseMapId;
  sites: SiteRecord[];
  selectedSiteId: number | null;
  savedLinks: LinkRecord[];
  activeLink: ActiveLinkLine | null;
  hoverProfilePoint: ProfilePoint | null;
  overlayBounds: { north: number; south: number; east: number; west: number } | null;
  coverageOverlayUrl: string | null;
  coverageOpacity: number;
  highlightedTxSites?: CombinedCoverageSource[];
  pickMode: "none" | "create-site" | "sample-coverage";
  onMapClick: (lat: number, lon: number) => void;
  onSiteClick: (site: SiteRecord) => void;
  onSiteDragEnd: (site: SiteRecord, lat: number, lon: number) => void;
  onCursorMove: (lat: number, lon: number) => void;
}

const BASE_TILES: Record<BaseMapId, { tiles: string[]; attribution: string; maxzoom: number }> = {
  osm: {
    tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
    attribution: "© OpenStreetMap",
    maxzoom: 19,
  },
  topo: {
    tiles: ["https://a.tile.opentopomap.org/{z}/{x}/{y}.png"],
    attribution: "© OpenTopoMap (CC-BY-SA)",
    maxzoom: 17,
  },
  satellite: {
    tiles: [
      "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    ],
    attribution: "© Esri World Imagery",
    maxzoom: 18,
  },
  gray: {
    tiles: ["https://a.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png"],
    attribution: "© OpenStreetMap © CARTO",
    maxzoom: 19,
  },
};

function makeBaseStyle(baseMap: BaseMapId): maplibregl.StyleSpecification {
  const cfg = BASE_TILES[baseMap];
  return {
    version: 8,
    sources: {
      basemap: {
        type: "raster",
        tiles: cfg.tiles,
        tileSize: 256,
        attribution: cfg.attribution,
        maxzoom: cfg.maxzoom,
      },
    },
    layers: [
      {
        id: "basemap-layer",
        type: "raster",
        source: "basemap",
        paint: baseMap === "gray" ? { "raster-saturation": -0.9 } : {},
      },
    ],
  };
}

export const MapView = forwardRef<MapViewHandle, MapViewProps>(function MapView(props, ref) {
  const {
    baseMap,
    sites,
    selectedSiteId,
    savedLinks,
    activeLink,
    hoverProfilePoint,
    overlayBounds,
    coverageOverlayUrl,
    coverageOpacity,
    highlightedTxSites,
    pickMode,
    onMapClick,
    onSiteClick,
    onSiteDragEnd,
    onCursorMove,
  } = props;

  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const siteMarkersRef = useRef<maplibregl.Marker[]>([]);
  const hoverMarkerRef = useRef<maplibregl.Marker | null>(null);
  const txHighlightMarkersRef = useRef<maplibregl.Marker[]>([]);
  const callbacksRef = useRef({ onMapClick, onSiteClick, onSiteDragEnd, onCursorMove });
  callbacksRef.current = { onMapClick, onSiteClick, onSiteDragEnd, onCursorMove };

  useImperativeHandle(ref, () => ({
    flyTo: (lat: number, lon: number, zoom = 13) => {
      mapRef.current?.flyTo({ center: [lon, lat], zoom, duration: 500 });
    },
    fitBounds: (bounds) => {
      mapRef.current?.fitBounds(
        [
          [bounds.west, bounds.south],
          [bounds.east, bounds.north],
        ],
        { padding: 48, duration: 700 }
      );
    },
    getMap: () => mapRef.current,
    captureSnapshot: () => {
      try {
        return mapRef.current?.getCanvas().toDataURL("image/png") ?? null;
      } catch {
        return null;
      }
    },
  }));

  // Inicializa MapLibre com preserveDrawingBuffer: true (F6)
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    let map: maplibregl.Map;
    try {
      map = new maplibregl.Map({
        container: containerRef.current,
        style: makeBaseStyle(baseMap),
        center: [-48.4636, -27.5976],
        zoom: 11,
        canvasContextAttributes: { preserveDrawingBuffer: true },
      });
    } catch {
      return;
    }

    map.addControl(new maplibregl.NavigationControl({ showCompass: true }), "bottom-right");
    map.addControl(new maplibregl.ScaleControl({ maxWidth: 140, unit: "metric" }), "bottom-left");

    map.on("click", (ev) => {
      callbacksRef.current.onMapClick(ev.lngLat.lat, ev.lngLat.lng);
    });
    map.on("mousemove", (ev) => {
      callbacksRef.current.onCursorMove(ev.lngLat.lat, ev.lngLat.lng);
    });
    // Evita ruído de erro de tile offline no console
    map.on("error", () => {
      /* erro de tile silencioso quando offline */
    });

    mapRef.current = map;
    return () => {
      map.remove();
      mapRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Troca de mapa base
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const apply = () => {
      if (map.getLayer("basemap-layer")) map.removeLayer("basemap-layer");
      if (map.getSource("basemap")) map.removeSource("basemap");
      const cfg = BASE_TILES[baseMap];
      map.addSource("basemap", {
        type: "raster",
        tiles: cfg.tiles,
        tileSize: 256,
        attribution: cfg.attribution,
        maxzoom: cfg.maxzoom,
      });
      const firstLayer = map.getStyle()?.layers?.[0]?.id;
      map.addLayer(
        {
          id: "basemap-layer",
          type: "raster",
          source: "basemap",
          paint: baseMap === "gray" ? { "raster-saturation": -0.9 } : {},
        },
        firstLayer
      );
    };
    if (map.isStyleLoaded()) apply();
    else map.once("load", apply);
  }, [baseMap]);

  // Cursor visual conforme pickMode
  useEffect(() => {
    const canvas = mapRef.current?.getCanvas();
    if (!canvas) return;
    canvas.style.cursor = pickMode === "none" ? "" : "crosshair";
  }, [pickMode]);

  // Marcadores de sites (cores por grupo + destaque Home + arraste)
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    siteMarkersRef.current.forEach((m) => m.remove());
    siteMarkersRef.current = [];

    for (const s of sites) {
      const el = document.createElement("div");
      const isSelected = s.id === selectedSiteId;
      const color = s.is_home ? "#f59e0b" : groupColor(s.group_name);
      el.className = "cursor-pointer flex items-center justify-center rounded-full shadow-md";
      el.style.width = s.is_home || isSelected ? "18px" : "13px";
      el.style.height = s.is_home || isSelected ? "18px" : "13px";
      el.style.background = color;
      el.style.border = isSelected ? "3px solid #ffffff" : "2px solid #0f172a";
      el.title = `${s.name}${s.is_home ? " (Home)" : ""}${s.group_name ? " • " + s.group_name : ""}`;
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        callbacksRef.current.onSiteClick(s);
      });

      const marker = new maplibregl.Marker({ element: el, draggable: s.can_write !== false })
        .setLngLat([s.lon, s.lat])
        .addTo(map);
      marker.on("dragend", () => {
        const ll = marker.getLngLat();
        callbacksRef.current.onSiteDragEnd(s, ll.lat, ll.lng);
      });
      siteMarkersRef.current.push(marker);
    }
  }, [sites, selectedSiteId]);

  // Enlaces salvos + enlace ativo no mapa
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    const drawLines = () => {
      const features: GeoJSON.Feature<GeoJSON.LineString>[] = savedLinks.map((lk) => ({
        type: "Feature",
        properties: {
          color: fadeMarginColor(lk.result?.fade_margin_db ?? 0),
          width: 2.5,
          name: lk.name,
        },
        geometry: {
          type: "LineString",
          coordinates: [
            [lk.tx_lon, lk.tx_lat],
            [lk.rx_lon, lk.rx_lat],
          ],
        },
      }));

      if (activeLink) {
        features.push({
          type: "Feature",
          properties: {
            color:
              activeLink.fadeMarginDb !== undefined
                ? fadeMarginColor(activeLink.fadeMarginDb)
                : "#38bdf8",
            width: 4.0,
            name: "Enlace ativo",
          },
          geometry: {
            type: "LineString",
            coordinates: [
              [activeLink.txLon, activeLink.txLat],
              [activeLink.rxLon, activeLink.rxLat],
            ],
          },
        });
      }

      const data: GeoJSON.FeatureCollection = { type: "FeatureCollection", features };
      const existing = map.getSource("links-src") as maplibregl.GeoJSONSource | undefined;
      if (existing) {
        existing.setData(data);
      } else {
        map.addSource("links-src", { type: "geojson", data });
        map.addLayer({
          id: "links-layer",
          type: "line",
          source: "links-src",
          paint: {
            "line-color": ["get", "color"],
            "line-width": ["get", "width"],
            "line-opacity": 0.9,
          },
        });
      }
    };

    if (map.isStyleLoaded()) drawLines();
    else map.once("load", drawLines);
  }, [savedLinks, activeLink]);

  // Marcador sincronizado com o cursor do gráfico de perfil (F3)
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    if (
      hoverProfilePoint &&
      hoverProfilePoint.lat !== undefined &&
      hoverProfilePoint.lon !== undefined
    ) {
      if (!hoverMarkerRef.current) {
        const el = document.createElement("div");
        el.style.width = "14px";
        el.style.height = "14px";
        el.style.borderRadius = "9999px";
        el.style.background = "#ef4444";
        el.style.border = "2px solid #ffffff";
        el.style.boxShadow = "0 0 8px rgba(239,68,68,0.8)";
        hoverMarkerRef.current = new maplibregl.Marker({ element: el })
          .setLngLat([hoverProfilePoint.lon, hoverProfilePoint.lat])
          .addTo(map);
      } else {
        hoverMarkerRef.current.setLngLat([hoverProfilePoint.lon, hoverProfilePoint.lat]);
      }
    } else if (hoverMarkerRef.current) {
      hoverMarkerRef.current.remove();
      hoverMarkerRef.current = null;
    }
  }, [hoverProfilePoint]);

  // Overlay de cobertura com cache-busting e opacidade ao vivo (F2, F6)
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    const applyOverlay = () => {
      if (map.getLayer("coverage-layer")) map.removeLayer("coverage-layer");
      if (map.getSource("coverage-src")) map.removeSource("coverage-src");
      if (!overlayBounds || !coverageOverlayUrl) return;
      const { north, south, east, west } = overlayBounds;
      map.addSource("coverage-src", {
        type: "image",
        url: coverageOverlayUrl,
        coordinates: [
          [west, north],
          [east, north],
          [east, south],
          [west, south],
        ],
      });
      const beforeId = map.getLayer("links-layer") ? "links-layer" : undefined;
      map.addLayer(
        {
          id: "coverage-layer",
          type: "raster",
          source: "coverage-src",
          paint: { "raster-opacity": coverageOpacity, "raster-fade-duration": 0 },
        },
        beforeId
      );
    };

    if (map.isStyleLoaded()) applyOverlay();
    else map.once("load", applyOverlay);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [overlayBounds?.north, overlayBounds?.south, overlayBounds?.east, overlayBounds?.west, coverageOverlayUrl]);

  // Marcadores destacados dos sites TX incluídos em cobertura combinada (C5)
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    for (const m of txHighlightMarkersRef.current) m.remove();
    txHighlightMarkersRef.current = [];
    if (!highlightedTxSites || highlightedTxSites.length === 0) return;
    for (const src of highlightedTxSites) {
      const el = document.createElement("div");
      el.title = `TX: ${src.site_name || src.name} (${src.freq_mhz} MHz)`;
      el.style.width = "16px";
      el.style.height = "16px";
      el.style.borderRadius = "9999px";
      el.style.background = "#f97316";
      el.style.border = "3px solid #ffffff";
      el.style.boxShadow = "0 0 10px rgba(249,115,22,0.9)";
      const marker = new maplibregl.Marker({ element: el })
        .setLngLat([src.lon, src.lat])
        .addTo(map);
      txHighlightMarkersRef.current.push(marker);
    }
    return () => {
      for (const m of txHighlightMarkersRef.current) m.remove();
      txHighlightMarkersRef.current = [];
    };
  }, [highlightedTxSites]);

  // Atualiza opacidade sem recarregar imagem
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !map.isStyleLoaded() || !map.getLayer("coverage-layer")) return;
    map.setPaintProperty("coverage-layer", "raster-opacity", coverageOpacity);
  }, [coverageOpacity]);

  return <div ref={containerRef} className="h-full w-full bg-slate-900" />;
});
