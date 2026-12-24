import type { AuthCapabilities, AuthMeResponse, ResolutionKey } from "../types";

export const CANONICAL_RESOLUTIONS: readonly ResolutionKey[] = [
  "rapida",
  "media",
  "alta",
  "ultra",
  "maxima",
] as const;

export const RESOLUTION_LABELS: Record<ResolutionKey, string> = {
  rapida: "Rápida (180×60 · ~3 s)",
  media: "Média (Padrão · 360×120 · ~8 s)",
  alta: "Alta (360×180 · ~15 s)",
  ultra: "Ultra (720×240 · ~40 s)",
  maxima: "Máxima (1080×320 · ~85 s)",
};

export function isResolutionAllowed(
  res: ResolutionKey,
  maxUserResolution: ResolutionKey | null
): boolean {
  if (maxUserResolution === null) return true;
  const idx = CANONICAL_RESOLUTIONS.indexOf(res);
  const maxIdx = CANONICAL_RESOLUTIONS.indexOf(maxUserResolution);
  if (idx === -1 || maxIdx === -1) return false;
  return idx <= maxIdx;
}

export function clampResolution(
  current: ResolutionKey,
  maxUserResolution: ResolutionKey | null
): ResolutionKey {
  if (isResolutionAllowed(current, maxUserResolution)) return current;
  return maxUserResolution ?? "rapida";
}

export function deriveAuthCapabilities(me: AuthMeResponse | null): AuthCapabilities {
  if (!me) {
    return {
      authMode: "local",
      isMultiuser: false,
      authenticated: false,
      isAdmin: false,
      maxUserResolution: null,
      pendingUsersCount: 0,
      user: null,
    };
  }
  const isMultiuser = me.auth_mode === "multiuser";
  const isAdmin = !isMultiuser || (me.authenticated && me.user?.role === "admin");
  return {
    authMode: me.auth_mode,
    isMultiuser,
    authenticated: !isMultiuser || me.authenticated,
    isAdmin,
    maxUserResolution: isAdmin ? null : (me.max_user_resolution ?? me.user_max_resolution ?? "alta"),
    pendingUsersCount: isAdmin ? (me.pending_users_count ?? 0) : 0,
    user: me.user,
  };
}

export async function copyTextWithFallback(text: string): Promise<boolean> {
  if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // fallback abaixo
    }
  }
  if (typeof document !== "undefined") {
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      const ok = document.execCommand("copy");
      document.body.removeChild(ta);
      return ok;
    } catch {
      return false;
    }
  }
  return false;
}
