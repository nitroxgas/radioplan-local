import type {
  AdminAuditEntry,
  AntennaRecord,
  AuthMeResponse,
  AuthUser,
  UserRole,
  BuiltinAntennaRecord,
  CombinedCoverageMode,
  CombinedCoverageRecord,
  CoverageJobStatus,
  CoverageRecord,
  CoverageSample,
  HealthData,
  LinkRecord,
  LinkResultData,
  ParsedCoords,
  PresetRecord,
  PopulationResponse,
  RegionalCacheStatus,
  SiteRecord,
  MeshMonitorConfig,
  MeshMonitorForceIncludeRecord,
  MeshMonitorLinkRecord,
  MeshMonitorPreviewResult,
  MeshMonitorStatus,
  MeshMonitorSyncResult,
  MeshMonitorTokenStatus,
} from "../types";

let _onUnauthorized: (() => void) | null = null;
let _csrfToken: string | null = null;

export function setOnUnauthorized(cb: (() => void) | null) {
  _onUnauthorized = cb;
}

export function clearCsrfToken() {
  _csrfToken = null;
}

function isMutationMethod(method?: string): boolean {
  const m = (method || "GET").toUpperCase();
  return m === "POST" || m === "PUT" || m === "PATCH" || m === "DELETE";
}

function withCsrfInit(init?: RequestInit): RequestInit {
  const base: RequestInit = { credentials: "same-origin", ...init };
  if (_csrfToken && isMutationMethod(base.method)) {
    const headers = new Headers(base.headers || undefined);
    if (!headers.has("X-CSRF-Token")) {
      headers.set("X-CSRF-Token", _csrfToken);
    }
    base.headers = headers;
  }
  return base;
}

function maybeNotifyUnauthorized(url: string, status: number) {
  if (status === 401 && !url.startsWith("/api/auth/")) {
    _csrfToken = null;
    if (_onUnauthorized) _onUnauthorized();
  }
}

async function reqBlob(url: string, init?: RequestInit): Promise<Blob> {
  const res = await fetch(url, withCsrfInit(init));
  if (!res.ok) {
    maybeNotifyUnauthorized(url, res.status);
    let detail = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      if (data?.detail) detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      // ignora
    }
    throw new Error(detail);
  }
  return res.blob();
}

async function reqJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, withCsrfInit(init));
  if (!res.ok) {
    maybeNotifyUnauthorized(url, res.status);
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (body?.detail) {
        detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
      }
    } catch {
      // ignora erro de parse
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export const api = {
  // Auth & Admin (Marco 9 / Marco 10 / Marco 11 CSRF em memória)
  authMe: async () => {
    const me = await reqJson<AuthMeResponse>("/api/auth/me");
    _csrfToken = me.user?.csrf_token ?? null;
    return me;
  },

  authBootstrap: async (body: { username: string; password: string; display_name?: string; email?: string }) => {
    const res = await reqJson<{ user: AuthUser }>("/api/auth/bootstrap", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    _csrfToken = res.user?.csrf_token ?? null;
    return res;
  },

  authRegister: (body: { username: string; password: string; display_name?: string; email?: string }) =>
    reqJson<{ user: AuthUser; detail: string }>("/api/auth/register", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  authLogin: async (body: { username: string; password: string }) => {
    const res = await reqJson<{ user: AuthUser }>("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    _csrfToken = res.user?.csrf_token ?? null;
    return res;
  },

  authLogout: async () => {
    try {
      return await reqJson<{ ok: boolean }>("/api/auth/logout", { method: "POST" });
    } finally {
      _csrfToken = null;
    }
  },

  authChangePassword: (body: { current_password: string; new_password: string }) =>
    reqJson<{ ok: boolean }>("/api/auth/change-password", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  authResetPassword: (body: { username: string; code: string; new_password: string }) =>
    reqJson<{ ok: boolean }>("/api/auth/reset-password", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  adminListUsers: async (status?: string): Promise<AuthUser[]> => {
    const res = await reqJson<{ users: AuthUser[]; pending_count: number }>("/api/admin/users");
    const list = res.users ?? [];
    return status ? list.filter((u) => u.status === status) : list;
  },

  adminApproveUser: (id: number) =>
    reqJson<AuthUser>(`/api/admin/users/${id}/approve`, { method: "POST" }),

  adminRejectUser: (id: number) =>
    reqJson<AuthUser>(`/api/admin/users/${id}/reject`, { method: "POST" }),

  adminDisableUser: (id: number) =>
    reqJson<AuthUser>(`/api/admin/users/${id}/disable`, { method: "POST" }),

  adminEnableUser: (id: number) =>
    reqJson<AuthUser>(`/api/admin/users/${id}/enable`, { method: "POST" }),

  adminSetUserRole: (id: number, role: UserRole) =>
    reqJson<AuthUser>(`/api/admin/users/${id}/role`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ role }),
    }),

  adminCreateResetCode: (id: number) =>
    reqJson<{ user_id: number; username: string; code: string; expires_at: string }>(
      `/api/admin/users/${id}/reset-code`,
      { method: "POST" }
    ),

  adminListAudit: async (limit = 100): Promise<AdminAuditEntry[]> => {
    const res = await reqJson<{ items: AdminAuditEntry[] }>(`/api/admin/audit?limit=${limit}`);
    return res.items ?? [];
  },

  health: () => reqJson<HealthData>("/api/health"),

  parseCoords: (q: string) =>
    reqJson<ParsedCoords>(`/api/coords/parse?q=${encodeURIComponent(q)}`),

  demElevation: (lat: number, lon: number) =>
    reqJson<{ elevation_m: number | null; available: boolean; cached: boolean; detail?: string }>(
      `/api/dem/elevation?lat=${lat}&lon=${lon}`
    ),

  listSites: (q?: string, group?: string) => {
    const p = new URLSearchParams();
    if (q) p.set("q", q);
    if (group) p.set("group", group);
    const qs = p.toString();
    return reqJson<SiteRecord[]>(`/api/sites${qs ? "?" + qs : ""}`);
  },

  createSite: (body: Record<string, unknown>) =>
    reqJson<SiteRecord>("/api/sites", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  updateSite: (id: number, body: Record<string, unknown>) =>
    reqJson<SiteRecord>(`/api/sites/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  deleteSite: (id: number) =>
    reqJson<{ deleted: boolean }>(`/api/sites/${id}`, { method: "DELETE" }),

  setHome: (id: number) =>
    reqJson<SiteRecord>(`/api/sites/${id}/set-home`, { method: "POST" }),

  importCsv: async (file: File, onDuplicate: "skip" | "update", autoElevation: boolean) => {
    const fd = new FormData();
    fd.append("file", file);
    return reqJson<{
      format: string;
      imported: number;
      updated: number;
      skipped: number;
      errors: Array<{ line: number; error: string }>;
    }>(
      `/api/sites/import-csv?on_duplicate=${onDuplicate}&auto_elevation=${autoElevation}`,
      { method: "POST", body: fd }
    );
  },

  listPresets: () => reqJson<PresetRecord[]>("/api/presets"),

  createPreset: (body: Record<string, unknown>) =>
    reqJson<PresetRecord>("/api/presets", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  updatePreset: (id: number, body: Record<string, unknown>) =>
    reqJson<PresetRecord>(`/api/presets/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  deletePreset: (id: number) =>
    reqJson<{ deleted: boolean }>(`/api/presets/${id}`, { method: "DELETE" }),

  calculateLink: (body: Record<string, unknown>, signal?: AbortSignal) =>
    reqJson<{
      tx_lat: number;
      tx_lon: number;
      tx_name: string;
      rx_lat: number;
      rx_lon: number;
      rx_name: string;
      result: LinkResultData;
    }>("/api/links/calculate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    }),

  listLinks: (q?: string, freqMin?: string, freqMax?: string) => {
    const p = new URLSearchParams();
    if (q) p.set("q", q);
    if (freqMin) p.set("freq_min", freqMin);
    if (freqMax) p.set("freq_max", freqMax);
    const qs = p.toString();
    return reqJson<LinkRecord[]>(`/api/links${qs ? "?" + qs : ""}`);
  },

  saveLink: (body: Record<string, unknown>) =>
    reqJson<LinkRecord>("/api/links", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  deleteLink: (id: number) =>
    reqJson<{ deleted: boolean }>(`/api/links/${id}`, { method: "DELETE" }),

  startCoverageJob: (body: Record<string, unknown>) =>
    reqJson<CoverageJobStatus>("/api/coverages/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  getCoverageJob: (jobId: string) =>
    reqJson<CoverageJobStatus>(`/api/coverages/jobs/${jobId}`),

  cancelCoverageJob: (jobId: string) =>
    reqJson<CoverageJobStatus>(`/api/coverages/jobs/${jobId}/cancel`, { method: "POST" }),

  listCoverages: (q?: string, minFreqMhz?: string, maxFreqMhz?: string) => {
    const p = new URLSearchParams();
    if (q) p.set("q", q);
    if (minFreqMhz) p.set("min_freq_mhz", minFreqMhz);
    if (maxFreqMhz) p.set("max_freq_mhz", maxFreqMhz);
    const qs = p.toString();
    return reqJson<CoverageRecord[]>(`/api/coverages${qs ? "?" + qs : ""}`);
  },

  combineCoverages: (body: {
    coverage_ids: number[];
    name?: string;
    mode?: CombinedCoverageMode;
    weak_color?: string;
    strong_color?: string;
    opacity?: number;
  }) =>
    reqJson<CombinedCoverageRecord>("/api/coverages/combine", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  listCombinedCoverages: () =>
    reqJson<CombinedCoverageRecord[]>("/api/coverages/combined"),

  getCombinedCoverage: (id: number) =>
    reqJson<CombinedCoverageRecord>(`/api/coverages/combined/${id}`),

  listBuiltinAntennas: () => reqJson<BuiltinAntennaRecord[]>("/api/antennas/builtins"),

  listAntennas: () => reqJson<AntennaRecord[]>("/api/antennas"),

  uploadAntenna: async (file: File, name?: string, description?: string, nominalGainDbi?: number) => {
    const fd = new FormData();
    fd.append("file", file);
    if (name && name.trim()) fd.append("name", name.trim());
    if (description && description.trim()) fd.append("description", description.trim());
    if (nominalGainDbi !== undefined && Number.isFinite(nominalGainDbi)) {
      fd.append("nominal_gain_dbi", String(nominalGainDbi));
    }
    return reqJson<AntennaRecord>("/api/antennas/upload", { method: "POST", body: fd });
  },

  patchAntenna: (id: number, body: { name?: string; description?: string; nominal_gain_dbi?: number; is_public?: boolean }) =>
    reqJson<AntennaRecord>(`/api/antennas/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  deleteAntenna: (id: number) =>
    reqJson<{ deleted: boolean }>(`/api/antennas/${id}`, { method: "DELETE" }),

  deleteCombinedCoverage: (id: number) =>
    reqJson<{ deleted: boolean }>(`/api/coverages/combined/${id}`, { method: "DELETE" }),

  deleteCoverage: (id: number) =>
    reqJson<{ deleted: boolean }>(`/api/coverages/${id}`, { method: "DELETE" }),

  updateLink: (id: number, body: Record<string, unknown>) =>
    reqJson<LinkRecord>(`/api/links/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  patchCoverage: (id: number, body: { name?: string; description?: string; is_public?: boolean }) =>
    reqJson<CoverageRecord>(`/api/coverages/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  updateCombinedCoverage: (
    id: number,
    body: {
      coverage_ids: number[];
      name?: string;
      mode?: CombinedCoverageMode;
      weak_color?: string;
      strong_color?: string;
      opacity?: number;
    }
  ) =>
    reqJson<CombinedCoverageRecord>(`/api/coverages/combined/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  patchCombinedCoverage: (id: number, body: { name?: string; mode?: CombinedCoverageMode; is_public?: boolean }) =>
    reqJson<CombinedCoverageRecord>(`/api/coverages/combined/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  exportCoveragePdf: (id: number, mapImageBase64?: string | null, useGet?: boolean) =>
    useGet
      ? reqBlob(`/api/coverages/${id}/export.pdf`)
      : reqBlob(`/api/coverages/${id}/export.pdf`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ map_image_base64: mapImageBase64 || null }),
        }),

  exportCombinedPdf: (id: number, mode: CombinedCoverageMode, mapImageBase64?: string | null, useGet?: boolean) =>
    useGet
      ? reqBlob(`/api/coverages/combined/${id}/export.pdf?mode=${mode}`)
      : reqBlob(`/api/coverages/combined/${id}/export.pdf?mode=${mode}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ mode, map_image_base64: mapImageBase64 || null }),
        }),

  exportLinkPdf: (body: Record<string, unknown>) =>
    reqBlob("/api/links/export.pdf", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  exportSavedLinkPdf: (id: number, mapImageBase64?: string | null, useGet?: boolean) =>
    useGet
      ? reqBlob(`/api/links/${id}/export.pdf`)
      : reqBlob(`/api/links/${id}/export.pdf`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ map_image_base64: mapImageBase64 || null }),
        }),

  getCoveragePopulation: (id: number) =>
    reqJson<PopulationResponse>(`/api/coverages/${id}/population`),

  computeCoveragePopulation: (id: number) =>
    reqJson<PopulationResponse>(`/api/coverages/${id}/population`, { method: "POST" }),

  getCombinedPopulation: (id: number) =>
    reqJson<PopulationResponse>(`/api/coverages/combined/${id}/population`),

  computeCombinedPopulation: (id: number, mode?: CombinedCoverageMode) =>
    reqJson<PopulationResponse>(
      `/api/coverages/combined/${id}/population${mode ? "?mode=" + mode : ""}`,
      { method: "POST" }
    ),

  getRegionalCacheStatus: () =>
    reqJson<RegionalCacheStatus>("/api/cache/regional/status"),

  clearRegionalCache: (kind: "clutter" | "population" | "all") =>
    reqJson<{ cleared: string[]; status: RegionalCacheStatus }>(`/api/cache/regional/${kind}`, {
      method: "DELETE",
    }),

  sampleCoverage: (id: number, lat: number, lon: number) =>
    reqJson<CoverageSample>(`/api/coverages/${id}/sample?lat=${lat}&lon=${lon}`),

  meshmonitorGetConfig: () =>
    reqJson<MeshMonitorConfig>("/api/integrations/meshmonitor/config"),

  meshmonitorSaveConfig: (patch: Partial<MeshMonitorConfig>) =>
    reqJson<MeshMonitorConfig>("/api/integrations/meshmonitor/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    }),

  meshmonitorSaveToken: (token: string) =>
    reqJson<MeshMonitorTokenStatus>("/api/integrations/meshmonitor/token", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    }),

  meshmonitorDeleteToken: () =>
    reqJson<MeshMonitorTokenStatus>("/api/integrations/meshmonitor/token", {
      method: "DELETE",
    }),

  meshmonitorTest: () =>
    reqJson<{ ok: boolean; source_id: string; node_count: number; sources: string[] }>(
      "/api/integrations/meshmonitor/test",
      { method: "POST" }
    ),

  meshmonitorPreview: () =>
    reqJson<MeshMonitorPreviewResult>("/api/integrations/meshmonitor/preview", {
      method: "POST",
    }),

  meshmonitorSync: () =>
    reqJson<MeshMonitorSyncResult>("/api/integrations/meshmonitor/sync", {
      method: "POST",
    }),

  meshmonitorStatus: () =>
    reqJson<MeshMonitorStatus>("/api/integrations/meshmonitor/status"),

  meshmonitorLinks: () =>
    reqJson<MeshMonitorLinkRecord[]>("/api/integrations/meshmonitor/links"),

  meshmonitorIgnored: () =>
    reqJson<MeshMonitorLinkRecord[]>("/api/integrations/meshmonitor/ignored"),

  meshmonitorUnignore: (nodeId: string, sourceId?: string) =>
    reqJson<MeshMonitorLinkRecord>(
      `/api/integrations/meshmonitor/links/${encodeURIComponent(nodeId)}/unignore`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(sourceId ? { source_id: sourceId } : {}),
      }
    ),

  meshmonitorResetManual: (
    nodeId: string,
    sourceId?: string,
    fields?: Array<"name" | "position" | "elevation" | "group" | "description">
  ) =>
    reqJson<MeshMonitorLinkRecord>(
      `/api/integrations/meshmonitor/links/${encodeURIComponent(nodeId)}/reset-manual`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ source_id: sourceId ?? null, fields: fields ?? null }),
      }
    ),

  meshmonitorForceIncludeList: () =>
    reqJson<MeshMonitorForceIncludeRecord[]>("/api/integrations/meshmonitor/force-include"),

  meshmonitorForceIncludeAdd: (nodeId: string, sourceId?: string) =>
    reqJson<MeshMonitorForceIncludeRecord>("/api/integrations/meshmonitor/force-include", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ node_id: nodeId, source_id: sourceId ?? null }),
    }),

  meshmonitorForceIncludeRemove: (nodeId: string, sourceId?: string) =>
    reqJson<{ ok: boolean; source_id: string; node_id: string }>(
      `/api/integrations/meshmonitor/force-include/${encodeURIComponent(nodeId)}` +
        (sourceId ? `?source_id=${encodeURIComponent(sourceId)}` : ""),
      { method: "DELETE" }
    ),
};
