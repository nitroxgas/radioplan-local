import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Radio,
  MapPin,
  Layers,
  Home,
  PanelLeftClose,
  PanelLeftOpen,
  HardDrive,
  Search,
  Antenna,
  LogIn,
  LogOut,
  Users,
  KeyRound,
  User as UserIcon,
} from "lucide-react";
import { api, setOnUnauthorized } from "./lib/api";
import { deriveAuthCapabilities } from "./lib/authHelpers";
import type {
  ActiveTab,
  AntennaRecord,
  AuthMeResponse,
  BaseMapId,
  BuiltinAntennaRecord,
  CombinedCoverageMode,
  CombinedCoverageRecord,
  CoverageRecord,
  CoverageSample,
  HealthData,
  LinkRecord,
  ParsedCoords,
  PresetRecord,
  ProfilePoint,
  SiteRecord,
} from "./types";
import { MapView, type MapViewHandle } from "./components/MapView";
import { SitesTab } from "./components/SitesTab";
import { LinksTab, type ExternalLinkSeed } from "./components/LinksTab";
import { CoverageTab } from "./components/CoverageTab";
import { AntennasTab } from "./components/AntennasTab";
import { BootstrapOverlay, AuthModal, ChangePasswordModal } from "./components/AuthModals";
import { AdminModal } from "./components/AdminModal";

export function App() {
  const mapRef = useRef<MapViewHandle | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [activeTab, setActiveTab] = useState<ActiveTab>("sites");
  const [baseMap, setBaseMap] = useState<BaseMapId>("satellite");

  const [authMe, setAuthMe] = useState<AuthMeResponse | null>(null);
  const [authLoaded, setAuthLoaded] = useState(false);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [changePassOpen, setChangePassOpen] = useState(false);
  const [adminModalOpen, setAdminModalOpen] = useState(false);
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const [sessionEpoch, setSessionEpoch] = useState(0);

  const auth = useMemo(() => deriveAuthCapabilities(authMe), [authMe]);

  const [health, setHealth] = useState<HealthData | null>(null);
  const [sites, setSites] = useState<SiteRecord[]>([]);
  const [presets, setPresets] = useState<PresetRecord[]>([]);
  const [savedLinks, setSavedLinks] = useState<LinkRecord[]>([]);
  const [coverages, setCoverages] = useState<CoverageRecord[]>([]);
  const [combinedList, setCombinedList] = useState<CombinedCoverageRecord[]>([]);
  const [antennas, setAntennas] = useState<AntennaRecord[]>([]);
  const [builtinAntennas, setBuiltinAntennas] = useState<BuiltinAntennaRecord[]>([]);

  const [globalQuery, setGlobalQuery] = useState("");
  const [selectedSiteId, setSelectedSiteId] = useState<number | null>(null);
  const [pickMode, setPickMode] = useState<"none" | "create-site" | "sample-coverage">("none");
  const [pickedCoords, setPickedCoords] = useState<{ lat: number; lon: number } | null>(null);
  const [cursorCoords, setCursorCoords] = useState<{ lat: number; lon: number } | null>(null);

  const [activeLinkLine, setActiveLinkLine] = useState<{
    txLat: number;
    txLon: number;
    rxLat: number;
    rxLon: number;
    fadeMarginDb?: number;
  } | null>(null);
  const [hoverProfilePoint, setHoverProfilePoint] = useState<ProfilePoint | null>(null);
  const [externalLinkSeed, setExternalLinkSeed] = useState<ExternalLinkSeed | null>(null);

  const [covSubTab, setCovSubTab] = useState<"individual" | "combine">("individual");
  const [activeCoverage, setActiveCoverage] = useState<CoverageRecord | null>(null);
  const [activeCombined, setActiveCombined] = useState<CombinedCoverageRecord | null>(null);
  const [combinedMode, setCombinedMode] = useState<CombinedCoverageMode>("best_signal");
  const [covOpacity, setCovOpacity] = useState(0.55);
  const [showWeak, setShowWeak] = useState(true);
  const [showStrong, setShowStrong] = useState(true);
  const [overlayVersion, setOverlayVersion] = useState(0);
  const [lastSample, setLastSample] = useState<{
    lat: number;
    lon: number;
    sample: CoverageSample;
  } | null>(null);

  // Relatório imprimível (F6)
  const [printReport, setPrintReport] = useState<{
    cov: CoverageRecord;
    coords: ParsedCoords | null;
    snapshotUrl: string | null;
  } | null>(null);
  const [printCombined, setPrintCombined] = useState<{
    comb: CombinedCoverageRecord;
    mode: CombinedCoverageMode;
    snapshotUrl: string | null;
  } | null>(null);

  const refreshSites = useCallback(async () => {
    setSites(await api.listSites());
  }, []);

  const refreshPresets = useCallback(async () => {
    setPresets(await api.listPresets());
  }, []);

  const refreshLinks = useCallback(async () => {
    setSavedLinks(await api.listLinks());
  }, []);

  const refreshCoverages = useCallback(async () => {
    setCoverages(await api.listCoverages());
  }, []);

  const refreshCombined = useCallback(async () => {
    setCombinedList(await api.listCombinedCoverages());
  }, []);

  const refreshAntennas = useCallback(async () => {
    setAntennas(await api.listAntennas());
  }, []);

  const loadAllData = useCallback(async () => {
    try {
      const me = await api.authMe();
      setAuthMe(me);
      setAuthLoaded(true);
      if (me.needs_bootstrap) {
        setSites([]);
        setPresets([]);
        setSavedLinks([]);
        setCoverages([]);
        setCombinedList([]);
        setAntennas([]);
        return;
      }
      const [h, s, p, l, c, cc, ants, builtins] = await Promise.all([
        api.health(),
        api.listSites(),
        api.listPresets(),
        api.listLinks(),
        api.listCoverages(),
        api.listCombinedCoverages(),
        api.listAntennas(),
        api.listBuiltinAntennas(),
      ]);
      setHealth(h);
      setSites(s);
      setPresets(p);
      setSavedLinks(l);
      setCoverages(c);
      setCombinedList(cc);
      setAntennas(ants);
      setBuiltinAntennas(builtins);
    } catch {
      setAuthLoaded(true);
    }
  }, []);

  // B1 + NB3: limpeza integral de estado em memória (incl. authMe) no logout, troca de conta ou 401
  const resetStateAndReload = useCallback(async () => {
    setAuthMe(null);
    setSites([]);
    setPresets([]);
    setSavedLinks([]);
    setCoverages([]);
    setCombinedList([]);
    setAntennas([]);
    setSelectedSiteId(null);
    setPickMode("none");
    setPickedCoords(null);
    setActiveLinkLine(null);
    setHoverProfilePoint(null);
    setExternalLinkSeed(null);
    setActiveCoverage(null);
    setActiveCombined(null);
    setLastSample(null);
    setPrintReport(null);
    setPrintCombined(null);
    setGlobalQuery("");
    setAccountMenuOpen(false);
    setAdminModalOpen(false);
    setChangePassOpen(false);
    setOverlayVersion((v) => v + 1);
    setSessionEpoch((e) => e + 1);
    await loadAllData();
  }, [loadAllData]);

  const refreshAuthMeOnly = useCallback(async () => {
    try {
      setAuthMe(await api.authMe());
    } catch {
      // ignora
    }
  }, []);

  useEffect(() => {
    void loadAllData();
  }, [loadAllData]);

  useEffect(() => {
    setOnUnauthorized(() => {
      void resetStateAndReload();
    });
    return () => setOnUnauthorized(null);
  }, [resetStateAndReload]);

  const globalMatches = useMemo(() => {
    const q = globalQuery.trim().toLowerCase();
    if (!q) return [];
    return sites.filter((s) => s.name.toLowerCase().includes(q) || s.group_name.toLowerCase().includes(q)).slice(0, 6);
  }, [globalQuery, sites]);

  const overlayBounds = useMemo(() => {
    if (covSubTab === "combine" && activeCombined) return activeCombined.bounds;
    if (activeCoverage) return activeCoverage.bounds;
    return null;
  }, [covSubTab, activeCombined, activeCoverage]);

  const coverageOverlayUrl = useMemo(() => {
    if (covSubTab === "combine" && activeCombined) {
      return `/api/coverages/combined/${activeCombined.id}/overlay.png?mode=${combinedMode}&show_weak=${showWeak}&show_strong=${showStrong}&v=${overlayVersion}`;
    }
    if (!activeCoverage) return null;
    // Cache-busting explícito ao trocar cobertura ou toggles Fraco/Forte (F6)
    return `/api/coverages/${activeCoverage.id}/overlay.png?show_weak=${showWeak}&show_strong=${showStrong}&v=${overlayVersion}`;
  }, [covSubTab, activeCombined, combinedMode, activeCoverage, showWeak, showStrong, overlayVersion]);

  function handleGoHome() {
    const home = sites.find((s) => s.is_home) ?? sites[0];
    if (home) {
      mapRef.current?.flyTo(home.lat, home.lon, home.zoom || 13);
      setSelectedSiteId(home.id);
    } else {
      mapRef.current?.flyTo(-27.5976, -48.4636, 11);
    }
  }

  async function handleMapClick(lat: number, lon: number) {
    if (pickMode === "create-site") {
      setPickedCoords({ lat, lon });
      setPickMode("none");
      setActiveTab("sites");
      setSidebarOpen(true);
      return;
    }
    if (pickMode === "sample-coverage" && activeCoverage) {
      try {
        const sample = await api.sampleCoverage(activeCoverage.id, lat, lon);
        setLastSample({ lat, lon, sample });
      } catch {
        // ignora
      }
    }
  }

  async function handleSiteDragEnd(site: SiteRecord, lat: number, lon: number) {
    if (site.can_write === false || !auth.authenticated) return;
    let elev = site.elevation_m;
    try {
      const ev = await api.demElevation(lat, lon);
      if (ev.available && ev.elevation_m !== null) elev = ev.elevation_m;
    } catch {
      // mantém elevação anterior
    }
    await api.updateSite(site.id, { lat, lon, elevation_m: elev });
    await refreshSites();
  }

  async function handlePrintReport(cov: CoverageRecord) {
    const snapshotUrl = mapRef.current?.captureSnapshot() ?? null;
    let coords: ParsedCoords | null = null;
    try {
      coords = await api.parseCoords(`${cov.lat}, ${cov.lon}`);
    } catch {
      coords = null;
    }
    setPrintCombined(null);
    setPrintReport({ cov, coords, snapshotUrl });
    window.setTimeout(() => window.print(), 200);
  }

  function handlePrintCombined(comb: CombinedCoverageRecord, mode: CombinedCoverageMode) {
    const snapshotUrl = mapRef.current?.captureSnapshot() ?? null;
    setPrintReport(null);
    setPrintCombined({ comb, mode, snapshotUrl });
    window.setTimeout(() => window.print(), 200);
  }

  return (
    <div className="relative flex h-full w-full flex-col bg-slate-950 text-slate-100">
      {/* Barra superior (no-print) */}
      <header className="no-print z-20 flex h-12 shrink-0 items-center justify-between gap-3 border-b border-slate-800 bg-slate-950/95 px-3">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setSidebarOpen((v) => !v)}
            className="rounded p-1.5 text-slate-300 hover:bg-slate-800"
            title={sidebarOpen ? "Recolher painel" : "Expandir painel"}
          >
            {sidebarOpen ? <PanelLeftClose className="h-4 w-4" /> : <PanelLeftOpen className="h-4 w-4" />}
          </button>
          <Radio className="h-4 w-4 text-sky-400" />
          <span className="text-sm font-bold tracking-tight text-white">RadioPlan Local</span>
        </div>

        {/* Busca global de sites */}
        <div className="relative hidden max-w-xs flex-1 sm:block">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-500" />
          <input
            value={globalQuery}
            onChange={(e) => setGlobalQuery(e.target.value)}
            placeholder="Buscar site no mapa..."
            className="w-full rounded-md border border-slate-800 bg-slate-900 py-1 pl-8 pr-2 text-xs text-slate-100 outline-none focus:border-sky-500"
          />
          {globalMatches.length > 0 && (
            <div className="absolute left-0 right-0 top-8 z-30 rounded-md border border-slate-700 bg-slate-900 shadow-xl">
              {globalMatches.map((s) => (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => {
                    mapRef.current?.flyTo(s.lat, s.lon, 14);
                    setSelectedSiteId(s.id);
                    setGlobalQuery("");
                  }}
                  className="flex w-full items-center justify-between px-2.5 py-1.5 text-left text-xs hover:bg-slate-800"
                >
                  <span className="truncate font-medium text-slate-100">{s.name}</span>
                  <span className="text-[10px] text-slate-400">{s.group_name}</span>
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Controles à direita */}
        <div className="flex items-center gap-2 text-xs">
          <select
            aria-label="Mapa base"
            value={baseMap}
            onChange={(e) => setBaseMap(e.target.value as BaseMapId)}
            className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-100"
          >
            <option value="osm">OSM Estrada</option>
            <option value="topo">OpenTopoMap</option>
            <option value="satellite">Satélite Esri</option>
            <option value="gray">OSM Cinza</option>
          </select>
          <button
            type="button"
            onClick={handleGoHome}
            className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-200 hover:bg-slate-800"
          >
            <Home className="h-3.5 w-3.5 text-amber-400" />
            <span className="hidden md:inline">Ir para Home</span>
          </button>
          {health && (
            <div
              className="hidden items-center gap-1 rounded-full border border-slate-800 bg-slate-900 px-2.5 py-1 text-[11px] text-slate-300 lg:inline-flex"
              title={health.dem_cache.path}
            >
              <HardDrive className="h-3 w-3 text-emerald-400" />
              DEM: {health.dem_cache.tiles_tif} tiles ({health.dem_cache.size_mb} MB)
              {health.dem_cache.offline ? " • offline" : ""}
            </div>
          )}
          {authLoaded && auth.isMultiuser && !auth.authenticated && (
            <button
              type="button"
              data-testid="open-auth-btn"
              onClick={() => setAuthModalOpen(true)}
              className="inline-flex items-center gap-1 rounded bg-sky-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-sky-500"
            >
              <LogIn className="h-3.5 w-3.5" />
              Entrar / Cadastrar
            </button>
          )}
          {authLoaded && auth.isMultiuser && auth.authenticated && auth.user && (
            <div className="relative flex items-center gap-1.5">
              {auth.isAdmin && (
                <button
                  type="button"
                  data-testid="open-admin-btn"
                  onClick={() => setAdminModalOpen(true)}
                  className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-200 hover:bg-slate-800"
                  title="Gerenciar usuários e auditoria"
                >
                  <Users className="h-3.5 w-3.5 text-sky-400" />
                  <span className="hidden sm:inline">Usuários</span>
                  {auth.pendingUsersCount > 0 && (
                    <span
                      data-testid="pending-users-badge"
                      className="rounded-full bg-amber-500 px-1.5 py-0.2 text-[10px] font-bold text-slate-950"
                    >
                      {auth.pendingUsersCount}
                    </span>
                  )}
                </button>
              )}
              <button
                type="button"
                data-testid="account-menu-btn"
                onClick={() => setAccountMenuOpen((v) => !v)}
                className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-200 hover:bg-slate-800"
              >
                <UserIcon className="h-3.5 w-3.5 text-emerald-400" />
                <span className="max-w-[110px] truncate">{auth.user.display_name || auth.user.username}</span>
                <span className="rounded bg-slate-800 px-1 text-[10px] text-slate-400">{auth.user.role}</span>
              </button>
              {accountMenuOpen && (
                <div className="absolute right-0 top-9 z-40 w-44 rounded-lg border border-slate-700 bg-slate-900 py-1 shadow-xl">
                  <div className="border-b border-slate-800 px-3 py-1.5 text-[11px] text-slate-400">
                    @{auth.user.username}
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setAccountMenuOpen(false);
                      setChangePassOpen(true);
                    }}
                    className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-xs text-slate-200 hover:bg-slate-800"
                  >
                    <KeyRound className="h-3.5 w-3.5" /> Trocar senha
                  </button>
                  <button
                    type="button"
                    data-testid="logout-btn"
                    onClick={async () => {
                      try {
                        await api.authLogout();
                      } catch {
                        // ignora
                      }
                      await resetStateAndReload();
                    }}
                    className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-xs text-red-300 hover:bg-slate-800"
                  >
                    <LogOut className="h-3.5 w-3.5" /> Sair
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      </header>

      {/* Workspace principal */}
      <div className="no-print relative flex min-h-0 flex-1">
        {sidebarOpen && (
          <aside className="z-10 flex w-[380px] max-w-[92vw] shrink-0 flex-col border-r border-slate-800 bg-slate-950/95">
            <nav className="grid grid-cols-4 border-b border-slate-800 text-xs font-medium">
              <button
                type="button"
                data-tab="sites"
                onClick={() => setActiveTab("sites")}
                className={`flex items-center justify-center gap-1.5 py-2.5 ${
                  activeTab === "sites"
                    ? "border-b-2 border-sky-400 text-sky-300"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <MapPin className="h-3.5 w-3.5" /> Sites
              </button>
              <button
                type="button"
                data-tab="links"
                onClick={() => setActiveTab("links")}
                className={`flex items-center justify-center gap-1.5 py-2.5 ${
                  activeTab === "links"
                    ? "border-b-2 border-sky-400 text-sky-300"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Radio className="h-3.5 w-3.5" /> Enlaces
              </button>
              <button
                type="button"
                data-tab="coverage"
                onClick={() => setActiveTab("coverage")}
                className={`flex items-center justify-center gap-1.5 py-2.5 ${
                  activeTab === "coverage"
                    ? "border-b-2 border-sky-400 text-sky-300"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Layers className="h-3.5 w-3.5" /> Cobertura
              </button>
              <button
                type="button"
                data-tab="antennas"
                onClick={() => setActiveTab("antennas")}
                className={`flex items-center justify-center gap-1 py-2.5 ${
                  activeTab === "antennas"
                    ? "border-b-2 border-sky-400 text-sky-300"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Antenna className="h-3.5 w-3.5" /> Antenas
              </button>
            </nav>

            <div className="min-h-0 flex-1 overflow-y-auto">
              {activeTab === "sites" && (
                <SitesTab
                  key={`sites-${sessionEpoch}`}
                  auth={auth}
                  sites={sites}
                  selectedSiteId={selectedSiteId}
                  pickMode={pickMode}
                  pickedCoords={pickedCoords}
                  onSelectSite={(s) => setSelectedSiteId(s?.id ?? null)}
                  onTogglePickCreate={() =>
                    setPickMode((m) => (m === "create-site" ? "none" : "create-site"))
                  }
                  onRefreshSites={refreshSites}
                  onFocusMap={(lat, lon, zoom) => mapRef.current?.flyTo(lat, lon, zoom)}
                />
              )}
              {activeTab === "links" && (
                <LinksTab
                  key={`links-${sessionEpoch}`}
                  auth={auth}
                  sites={sites}
                  presets={presets}
                  savedLinks={savedLinks}
                  antennas={antennas}
                  externalSeed={externalLinkSeed}
                  onRefreshLinks={refreshLinks}
                  onRefreshPresets={refreshPresets}
                  onActiveLinkChange={setActiveLinkLine}
                  onHoverProfilePoint={setHoverProfilePoint}
                  getMap={() => mapRef.current?.getMap() ?? null}
                />
              )}
              {activeTab === "coverage" && (
                <CoverageTab
                  key={`cov-${sessionEpoch}`}
                  auth={auth}
                  sites={sites}
                  presets={presets}
                  coverages={coverages}
                  antennas={antennas}
                  builtinAntennas={builtinAntennas}
                  activeCoverage={activeCoverage}
                  combinedList={combinedList}
                  activeCombined={activeCombined}
                  combinedMode={combinedMode}
                  subTab={covSubTab}
                  opacity={covOpacity}
                  showWeak={showWeak}
                  showStrong={showStrong}
                  pickMode={pickMode}
                  lastSample={lastSample}
                  onSubTabChange={(t) => {
                    setCovSubTab(t);
                    setOverlayVersion((v) => v + 1);
                  }}
                  onSelectCoverage={(cov) => {
                    setActiveCoverage(cov);
                    setLastSample(null);
                    setOverlayVersion((v) => v + 1);
                    if (cov) mapRef.current?.flyTo(cov.lat, cov.lon, 11);
                  }}
                  getMap={() => mapRef.current?.getMap() ?? null}
                  onSelectCombined={(comb) => {
                    setActiveCombined(comb);
                    if (comb) {
                      setCombinedMode(comb.mode);
                      mapRef.current?.fitBounds(comb.bounds);
                    }
                    setOverlayVersion((v) => v + 1);
                  }}
                  onCombinedModeChange={(m) => {
                    setCombinedMode(m);
                    setOverlayVersion((v) => v + 1);
                  }}
                  onOpacityChange={setCovOpacity}
                  onToggleWeak={(v) => {
                    setShowWeak(v);
                    setOverlayVersion((x) => x + 1);
                  }}
                  onToggleStrong={(v) => {
                    setShowStrong(v);
                    setOverlayVersion((x) => x + 1);
                  }}
                  onToggleSampleMode={() =>
                    setPickMode((m) => (m === "sample-coverage" ? "none" : "sample-coverage"))
                  }
                  onRefreshCoverages={refreshCoverages}
                  onRefreshCombined={refreshCombined}
                  onOpenLinkToPoint={(cov, lat, lon) => {
                    setExternalLinkSeed({
                      txSiteId: cov.site_id,
                      txLat: cov.lat,
                      txLon: cov.lon,
                      txName: cov.site_name || cov.name,
                      rxLat: lat,
                      rxLon: lon,
                      rxName: `${lat.toFixed(4)}, ${lon.toFixed(4)}`,
                      freqMhz: cov.freq_mhz,
                    });
                    setPickMode("none");
                    setActiveTab("links");
                  }}
                  onPrintReport={(cov) => void handlePrintReport(cov)}
                  onPrintCombined={(comb, mode) => handlePrintCombined(comb, mode)}
                />
              )}
              {activeTab === "antennas" && (
                <AntennasTab
                  key={`ant-${sessionEpoch}`}
                  auth={auth}
                  antennas={antennas}
                  builtins={builtinAntennas}
                  onRefreshAntennas={refreshAntennas}
                />
              )}
            </div>
          </aside>
        )}

        <main className="relative flex-1">
          <MapView
            ref={mapRef}
            baseMap={baseMap}
            sites={sites}
            selectedSiteId={selectedSiteId}
            savedLinks={savedLinks}
            activeLink={activeLinkLine}
            hoverProfilePoint={hoverProfilePoint}
            overlayBounds={overlayBounds}
            coverageOverlayUrl={coverageOverlayUrl}
            coverageOpacity={covOpacity}
            highlightedTxSites={covSubTab === "combine" && activeCombined ? activeCombined.sources : undefined}
            pickMode={pickMode}
            onMapClick={(lat, lon) => void handleMapClick(lat, lon)}
            onSiteClick={(s) => {
              setSelectedSiteId(s.id);
              setActiveTab("sites");
              setSidebarOpen(true);
            }}
            onSiteDragEnd={(s, lat, lon) => void handleSiteDragEnd(s, lat, lon)}
            onCursorMove={(lat, lon) => setCursorCoords({ lat, lon })}
          />
          {cursorCoords && (
            <div className="pointer-events-none absolute bottom-2 right-12 rounded bg-slate-950/80 px-2 py-0.5 font-mono text-[11px] text-slate-200">
              {cursorCoords.lat.toFixed(5)}, {cursorCoords.lon.toFixed(5)}
            </div>
          )}
        </main>
      </div>

      {authLoaded && authMe?.needs_bootstrap && (
        <BootstrapOverlay onSuccess={resetStateAndReload} />
      )}
      <AuthModal
        open={authModalOpen}
        onClose={() => setAuthModalOpen(false)}
        onAuthenticated={resetStateAndReload}
      />
      <ChangePasswordModal
        open={changePassOpen}
        onClose={() => setChangePassOpen(false)}
      />
      <AdminModal
        open={adminModalOpen}
        onClose={() => setAdminModalOpen(false)}
        onUsersChanged={refreshAuthMeOnly}
      />

      {/* Relatório Imprimível (@media print — F6) */}
      {printReport && (
        <section className="print-only p-6 text-slate-900">
          <h1 className="text-xl font-bold">RadioPlan Local — Relatório de Cobertura</h1>
          <p className="text-sm text-slate-600">{printReport.cov.name}</p>
          {printReport.snapshotUrl && (
            <img
              src={printReport.snapshotUrl}
              alt="Mapa de cobertura"
              className="my-4 max-h-[420px] w-full rounded border border-slate-300 object-contain"
            />
          )}
          <div className="grid grid-cols-2 gap-2 text-xs">
            <div><b>Site:</b> {printReport.cov.site_name || printReport.cov.name}</div>
            <div><b>Frequência:</b> {printReport.cov.freq_mhz} MHz</div>
            <div><b>Decimal:</b> {printReport.cov.lat.toFixed(6)}, {printReport.cov.lon.toFixed(6)}</div>
            {printReport.coords && (
              <>
                <div><b>DMS:</b> {printReport.coords.dms.formatted}</div>
                <div><b>QRA:</b> {printReport.coords.qra.qra6} / {printReport.coords.qra.qra8}</div>
                {printReport.coords.utm && <div><b>UTM:</b> {printReport.coords.utm.formatted}</div>}
              </>
            )}
            <div><b>Alcance:</b> {printReport.cov.max_range_km} km ({printReport.cov.resolution})</div>
            <div><b>Limiares:</b> Fraco {printReport.cov.weak_threshold_dbm} dBm / Forte {printReport.cov.strong_threshold_dbm} dBm</div>
            <div><b>Área Fraco:</b> {printReport.cov.weak_area_km2.toFixed(2)} km²</div>
            <div><b>Área Forte:</b> {printReport.cov.strong_area_km2.toFixed(2)} km²</div>
            <div><b>Área Total:</b> {printReport.cov.total_area_km2.toFixed(2)} km²</div>
          </div>
        </section>
      )}

      {printCombined && (
        <section className="print-only p-6 text-slate-900">
          <h1 className="text-xl font-bold">RadioPlan Local — Relatório de Cobertura Combinada</h1>
          <p className="text-sm text-slate-600">
            {printCombined.comb.name} — Modo: {printCombined.mode === "overlap" ? "Redundância (Sobreposição)" : "Melhor Sinal (Fraco/Forte)"}
          </p>
          {printCombined.snapshotUrl && (
            <img
              src={printCombined.snapshotUrl}
              alt="Mapa de cobertura combinada"
              className="my-4 max-h-[420px] w-full rounded border border-slate-300 object-contain"
            />
          )}
          <div className="grid grid-cols-2 gap-2 text-xs">
            <div><b>Estações incluídas:</b> {printCombined.comb.sources.length}</div>
            <div><b>Área Total:</b> {printCombined.comb.area_total_km2.toFixed(2)} km²</div>
            <div><b>Área Forte:</b> {printCombined.comb.area_strong_km2.toFixed(2)} km²</div>
            <div><b>Área Fraco:</b> {printCombined.comb.area_weak_km2.toFixed(2)} km²</div>
            <div><b>Sobreposição ≥2 est.:</b> {printCombined.comb.area_overlap_2plus_km2.toFixed(2)} km²</div>
            <div><b>Ganho vs maior indiv.:</b> +{printCombined.comb.gain_km2.toFixed(2)} km²</div>
          </div>
          <div className="mt-3 text-xs">
            <b>Estações participantes:</b>
            <ul className="mt-1 list-disc pl-5">
              {printCombined.comb.sources.map((s) => (
                <li key={s.id}>
                  {s.site_name || s.name} ({s.freq_mhz} MHz) — {s.lat.toFixed(5)}, {s.lon.toFixed(5)}
                </li>
              ))}
            </ul>
          </div>
        </section>
      )}
    </div>
  );
}
