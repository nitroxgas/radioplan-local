import { useState } from "react";
import { Globe, Lock } from "lucide-react";
import type { AuthCapabilities } from "../types";

interface VisibilityControlProps {
  auth: AuthCapabilities;
  isPublic?: boolean;
  onToggle?: (nextPublic: boolean) => Promise<void>;
  onError?: (message: string) => void;
}

export function VisibilityControl({ auth, isPublic, onToggle, onError }: VisibilityControlProps) {
  const [busy, setBusy] = useState(false);

  // Em modo local: zero mudança visual
  if (!auth.isMultiuser) return null;

  // Usuário comum ou visitante anônimo: badge discreto "Público" quando is_public=true
  if (!auth.isAdmin) {
    if (!isPublic) return null;
    return (
      <span
        data-testid="public-badge"
        className="inline-flex items-center gap-0.5 rounded bg-sky-900/60 px-1.5 py-0.5 text-[10px] font-medium text-sky-300 border border-sky-700/60"
        title="Recurso público (somente leitura)"
      >
        <Globe className="h-2.5 w-2.5" />
        Público
      </span>
    );
  }

  // Admin: toggle discreto Público / Privado
  if (!onToggle) {
    return isPublic ? (
      <span className="inline-flex items-center gap-0.5 rounded bg-sky-900/60 px-1.5 py-0.5 text-[10px] font-medium text-sky-300 border border-sky-700/60">
        <Globe className="h-2.5 w-2.5" />
        Público
      </span>
    ) : null;
  }

  return (
    <button
      type="button"
      disabled={busy}
      data-testid="visibility-toggle"
      title={isPublic ? "Visível a todos (clique para tornar privado)" : "Privado (clique para publicar)"}
      onClick={async (e) => {
        e.stopPropagation();
        setBusy(true);
        try {
          await onToggle(!isPublic);
        } catch (err) {
          onError?.(err instanceof Error ? err.message : "Erro ao alterar visibilidade");
        } finally {
          setBusy(false);
        }
      }}
      className={`inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[10px] font-medium border transition ${
        isPublic
          ? "bg-sky-900/60 text-sky-200 border-sky-600/70 hover:bg-sky-800/70"
          : "bg-slate-800/80 text-slate-400 border-slate-700 hover:text-slate-200"
      }`}
    >
      {isPublic ? <Globe className="h-2.5 w-2.5" /> : <Lock className="h-2.5 w-2.5" />}
      {isPublic ? "Público" : "Privado"}
    </button>
  );
}
