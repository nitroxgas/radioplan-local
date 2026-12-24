export interface SiteRecord {
  id: number;
  name: string;
  lat: number;
  lon: number;
  elevation_m: number | null;
  group_name: string;
  description: string;
  zoom: number;
  is_home: boolean;
  created_at: string;
  updated_at: string;
}

export interface PresetRecord {
  id: number;
  name: string;
  description: string;
  freq_mhz: number;
  tx_power_w: number;
  tx_line_loss_db: number;
  tx_antenna_gain_dbi: number;
  rx_antenna_gain_dbi: number;
  rx_line_loss_db: number;
  rx_sensitivity_dbm: number;
  reliability_pct: number;
  use_two_rays: boolean;
  antenna_type: "Omni" | "Ellipse" | "Cardio" | "Yagi";
  is_builtin: boolean;
}

export interface ProfilePoint {
  distance_m: number;
  terrain_m: number;
  bulge_m: number;
  los_height_m: number;
  fresnel_radius_m: number;
  clearance_m: number;
  clearance_pct: number | null;
  lat?: number;
  lon?: number;
}

export interface LinkResultData {
  distance_km: number;
  precision_m: number;
  freq_mhz: number;
  azimuth_tx_tn: number;
  azimuth_rx_tn: number;
  tilt_tx_deg: number;
  tilt_rx_deg: number;
  ground_tx_m: number;
  ground_rx_m: number;
  tx_power_dbm: number;
  eirp_dbm: number;
  eirp_w: number;
  system_gain_db: number;
  fspl_db: number;
  terrain_loss_db: number;
  statistical_loss_db: number;
  total_path_loss_db: number;
  received_dbm: number;
  received_uv: number;
  field_strength_dbuvm: number;
  rx_sensitivity_dbm: number;
  fade_margin_db: number;
  reliability_pct: number;
  use_two_rays: boolean;
  two_ray_applied: boolean;
  los_clear: boolean;
  fresnel60_clear: boolean;
  fresnel100_clear: boolean;
  min_clearance_m: number;
  min_clearance_pct: number;
  worst_obstruction_distance_m: number;
  tx_antenna_atten_db?: number;
  rx_antenna_atten_db?: number;
  kwx: number;
  warnings: string[];
  clutter_enabled?: boolean;
  clutter_loss_db?: number;
  clutter_tx_label?: string;
  clutter_rx_label?: string;
  clutter_source?: string;
  profile?: ProfilePoint[];
}

export interface LinkRecord {
  id: number;
  name: string;
  description: string;
  tx_site_id: number | null;
  rx_site_id: number | null;
  tx_name: string;
  tx_lat: number;
  tx_lon: number;
  tx_antenna_height_m: number;
  rx_name: string;
  rx_lat: number;
  rx_lon: number;
  rx_antenna_height_m: number;
  freq_mhz: number;
  params: Record<string, unknown>;
  result: LinkResultData;
}

export interface CoverageRecord {
  id: number;
  name: string;
  description: string;
  site_id: number | null;
  site_name: string;
  lat: number;
  lon: number;
  antenna_height_m: number;
  mobile_height_m: number;
  freq_mhz: number;
  resolution: "rapida" | "media" | "alta" | "ultra" | "maxima";
  antenna_id?: number | null;
  tilt_deg?: number;
  max_range_km: number;
  weak_threshold_dbm: number;
  strong_threshold_dbm: number;
  params: Record<string, unknown>;
  bounds: { north: number; south: number; east: number; west: number };
  weak_area_km2: number;
  strong_area_km2: number;
  total_area_km2: number;
  created_at: string;
}

export interface CoverageJobStatus {
  job_id: string;
  status: "queued" | "running" | "completed" | "cancelled" | "failed";
  progress: number;
  message: string;
  coverage_id: number | null;
  error: string | null;
}

export interface CoverageSample {
  out_of_bounds: boolean;
  received_dbm: number | null;
  received_uv: number | null;
  field_strength_dbuvm: number | null;
  band: "strong" | "weak" | "below_threshold" | null;
}

export interface ParsedCoords {
  input_format: "decimal" | "dms" | "qra" | "utm";
  lat: number;
  lon: number;
  dms: { lat: string; lon: string; formatted: string };
  qra: { qra6: string; qra8: string };
  utm: {
    zone: number;
    hemisphere: "N" | "S";
    mgrs_band: string;
    easting: number;
    northing: number;
    formatted: string;
  } | null;
}

export interface HealthData {
  status: string;
  version: string;
  dem_cache: {
    path: string;
    tiles_tif: number;
    tiles_ocean: number;
    size_mb: number;
    offline: boolean;
  };
}

export type BaseMapId = "osm" | "topo" | "satellite" | "gray";
export type ActiveTab = "sites" | "links" | "coverage" | "antennas";

export type CombinedCoverageMode = "best_signal" | "overlap";

export interface CombinedCoverageSource {
  id: number;
  name: string;
  site_name: string;
  lat: number;
  lon: number;
  freq_mhz: number;
  max_range_km: number;
  total_area_km2: number;
}

export interface CombinedCoverageRecord {
  id: number;
  name: string;
  mode: CombinedCoverageMode;
  coverage_ids: number[];
  sources: CombinedCoverageSource[];
  north: number;
  south: number;
  east: number;
  west: number;
  bounds: { north: number; south: number; east: number; west: number };
  area_weak_km2: number;
  area_strong_km2: number;
  area_total_km2: number;
  area_overlap_2plus_km2: number;
  individual_max_total_km2: number;
  gain_km2: number;
  warnings: string[];
  weak_color: string;
  strong_color: string;
  opacity: number;
  grid_relpath: string;
  created_at: string;
}

export interface AntennaRecord {
  id: number;
  name: string;
  description: string;
  source_format: "rm_360" | "rm_541" | "rm_720";
  nominal_gain_dbi: number;
  h_atten_db: number[];
  v_atten_db: number[] | null;
  hpbw_h_deg: number;
  hpbw_v_deg: number | null;
  front_to_back_db: number;
  max_atten_db: number;
  warnings: string[];
  original_filename: string;
  created_at: string;
}

export interface BuiltinAntennaRecord {
  key: "omni" | "ellipse" | "cardio" | "yagi";
  name: string;
  description: string;
  source_format: "builtin";
  nominal_gain_dbi: number;
  h_atten_db: number[];
  v_atten_db: number[];
  hpbw_h_deg: number;
  hpbw_v_deg: number;
  front_to_back_db: number;
  max_atten_db: number;
  warnings: string[];
}

export interface PopulationResult {
  population_strong: number;
  population_weak: number;
  population_total: number;
  population_redundant?: number;
  mode: string;
  source: string;
  year: number;
  resolution_m: number;
  countries: string[];
  estimated_countries: string[];
  from_cache: boolean;
  computed_at: string;
}

export interface PopulationResponse {
  calculated: boolean;
  population: PopulationResult | null;
}

export interface RegionalCacheBucket {
  files: number;
  bytes: number;
  regions: string[];
  updated_at: string | null;
  source: string;
}

export interface RegionalCacheStatus {
  clutter: RegionalCacheBucket;
  population: RegionalCacheBucket;
  total_bytes: number;
}
