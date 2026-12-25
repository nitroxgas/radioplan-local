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
  owner_id?: number | null;
  is_public?: boolean;
  can_write?: boolean;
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
  owner_id?: number | null;
  is_public?: boolean;
  can_write?: boolean;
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
  field_verdict?: FieldVerdict;
}

export type FieldVerdictStatus = "bom" | "marginal" | "ruim";

export interface FieldVerdictFactor {
  key: string;
  label: string;
  value: number | string | boolean | null;
  unit: string;
  status: string;
  detail: string;
}

export interface FieldVerdict {
  status: FieldVerdictStatus;
  label: string;
  summary: string;
  factors: FieldVerdictFactor[];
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
  owner_id?: number | null;
  is_public?: boolean;
  can_write?: boolean;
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
  owner_id?: number | null;
  is_public?: boolean;
  can_write?: boolean;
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
  owner_id?: number | null;
  is_public?: boolean;
  can_write?: boolean;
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
  owner_id?: number | null;
  is_public?: boolean;
  can_write?: boolean;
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

export type MeshMonitorTokenSource = "env" | "file" | "none";
export type MeshMonitorGroupMode = "single" | "by_role";
export type MeshMonitorAction = "new" | "updated" | "unchanged" | "ignored" | "protected" | "missing";

export interface MeshMonitorTokenStatus {
  has_token: boolean;
  token_source: MeshMonitorTokenSource;
  token_mask: string | null;
  warning?: string;
}

export interface MeshMonitorConfig extends MeshMonitorTokenStatus {
  base_url: string;
  source_id: string;
  active_only: boolean;
  since_days: number;
  min_precision_bits: number;
  skip_mobile: boolean;
  skip_ignored: boolean;
  skip_hidden: boolean;
  skip_meshcore: boolean;
  group_mode: MeshMonitorGroupMode;
  sync_interval_min: number;
  timeout_s: number;
  publish_public_sites?: boolean;
  updated_at: string | null;
}

export interface MeshMonitorCounts {
  new: number;
  updated: number;
  unchanged: number;
  ignored: number;
  protected: number;
  missing: number;
}

export interface MeshMonitorPreviewItem {
  node_id: string;
  site_id?: number;
  name: string;
  role: string;
  hw_model: string;
  action: MeshMonitorAction;
  reason: string;
  diff: Record<string, { de: unknown; para: unknown }>;
  protected_fields: string[];
  possible_match: string | null;
  warnings: string[];
  lat?: number;
  lon?: number;
  elevation_m?: number | null;
  group_name?: string;
  last_heard?: number | null;
  force_included?: boolean;
}

export interface MeshMonitorPreviewResult {
  source_id: string;
  counts: MeshMonitorCounts;
  items: MeshMonitorPreviewItem[];
}

export interface MeshMonitorSyncResult extends MeshMonitorPreviewResult {
  applied: {
    created: number;
    updated: number;
    touched_links: number;
  };
}

export interface MeshMonitorStatus extends MeshMonitorTokenStatus {
  last_run_at: string | null;
  last_run_kind: string | null;
  last_result: string | null;
  last_error: string | null;
  last_counts: MeshMonitorCounts | null;
  sync_interval_min: number;
  is_running: boolean;
}

export interface MeshMonitorLinkRecord {
  source_id: string;
  node_id: string;
  node_num: number | null;
  site_id: number | null;
  last_synced_name: string | null;
  last_synced_lat: number | null;
  last_synced_lon: number | null;
  last_synced_elevation: number | null;
  last_synced_group: string | null;
  last_synced_description: string | null;
  last_heard: number | null;
  last_synced_at: string | null;
  raw_role: string | null;
  raw_hw_model: string | null;
  manual_name: boolean;
  manual_position: boolean;
  manual_elevation: boolean;
  manual_group: boolean;
  manual_description: boolean;
  ignored: boolean;
  created_at: string;
}

export interface MeshMonitorForceIncludeRecord {
  source_id: string;
  node_id: string;
  created_at: string;
}

export type AuthMode = "local" | "multiuser";
export type UserRole = "admin" | "user";
export type UserStatus = "pending" | "active" | "disabled" | "rejected";
export type ResolutionKey = "rapida" | "media" | "alta" | "ultra" | "maxima";

export interface AuthUser {
  id: number;
  username: string;
  display_name: string;
  email: string;
  role: UserRole;
  status: UserStatus;
  home_site_id: number | null;
  created_at: string;
  approved_at: string | null;
  last_login_at: string | null;
  csrf_token?: string;
}

export interface AuthMeResponse {
  auth_mode: AuthMode;
  needs_bootstrap: boolean;
  authenticated: boolean;
  user: AuthUser | null;
  user_max_resolution?: ResolutionKey;
  max_user_resolution: ResolutionKey | null;
  pending_users_count: number;
  quotas?: Record<string, number> | null;
}

export interface AdminAuditEntry {
  id: number;
  actor_user_id: number | null;
  actor_username: string | null;
  action: string;
  target_type: string | null;
  target_id: number | null;
  detail: Record<string, unknown> | string | null;
  ip: string | null;
  created_at: string;
}

export interface AuthCapabilities {
  authMode: AuthMode;
  isMultiuser: boolean;
  authenticated: boolean;
  isAdmin: boolean;
  maxUserResolution: ResolutionKey | null;
  pendingUsersCount: number;
  user: AuthUser | null;
}
