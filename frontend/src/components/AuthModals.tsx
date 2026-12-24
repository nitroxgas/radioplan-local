import { useState } from "react";
import { Shield, LogIn, UserPlus, KeyRound, X } from "lucide-react";
import { api } from "../lib/api";

interface BootstrapOverlayProps {
  onSuccess: () => Promise<void>;
}

export function BootstrapOverlay({ onSuccess }: BootstrapOverlayProps) {
  const [username, setUsername] = useState("admin");
  const [displayName, setDisplayName] = useState("Administrador");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
    if (password.length < 8) {
      setErr("A senha deve ter pelo menos 8 caracteres.");
      return;
    }
    if (password !== confirm) {
      setErr("As senhas não conferem.");
      return;
    }
    setBusy(true);
    try {
      await api.authBootstrap({
        username: username.trim(),
        password,
        display_name: displayName.trim() || username.trim(),
        email: email.trim(),
      });
      setPassword("");
      setConfirm("");
      await onSuccess();
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "Erro ao criar conta administrador.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      data-testid="bootstrap-overlay"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/95 p-4"
    >
      <form
        onSubmit={handleSubmit}
        className="w-full max-w-md rounded-xl border border-slate-700 bg-slate-900 p-6 shadow-2xl space-y-3"
      >
        <div className="flex items-center gap-2 text-sky-400">
          <Shield className="h-5 w-5" />
          <h2 className="text-base font-semibold text-slate-100">
            Criar conta Administrador inicial
          </h2>
        </div>
        <p className="text-xs text-slate-400">
          Primeira execução no modo multiusuário. Crie o administrador inicial para gerenciar usuários e publicar recursos.
        </p>

        {err && (
          <div className="rounded border border-red-700/70 bg-red-950/60 px-3 py-2 text-xs text-red-200">
            {err}
          </div>
        )}

        <div>
          <label className="text-xs text-slate-300">Usuário (3–32 caracteres: a-z, 0-9, . _ -)</label>
          <input
            type="text"
            required
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="username"
            className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
          />
        </div>
        <div>
          <label className="text-xs text-slate-300">Nome de exibição</label>
          <input
            type="text"
            value={displayName}
            onChange={(e) => setDisplayName(e.target.value)}
            className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
          />
        </div>
        <div>
          <label className="text-xs text-slate-300">E-mail (opcional)</label>
          <input
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
          />
        </div>
        <div>
          <label className="text-xs text-slate-300">Senha (mínimo 8 caracteres)</label>
          <input
            type="password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="new-password"
            className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
          />
        </div>
        <div>
          <label className="text-xs text-slate-300">Confirmar senha</label>
          <input
            type="password"
            required
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            autoComplete="new-password"
            className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
          />
        </div>
        <button
          type="submit"
          disabled={busy}
          className="w-full rounded bg-sky-600 py-2 text-sm font-medium text-white hover:bg-sky-500 disabled:opacity-50"
        >
          {busy ? "Criando administrador..." : "Criar Administrador e Entrar"}
        </button>
      </form>
    </div>
  );
}

interface AuthModalProps {
  open: boolean;
  onClose: () => void;
  onAuthenticated: () => Promise<void>;
}

export function AuthModal({ open, onClose, onAuthenticated }: AuthModalProps) {
  const [mode, setMode] = useState<"login" | "register" | "reset">("login");
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [resetCode, setResetCode] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!open) return null;

  function clearSecretsAndClose() {
    setPassword("");
    setResetCode("");
    setErr(null);
    setInfo(null);
    onClose();
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
    setInfo(null);
    setBusy(true);
    try {
      if (mode === "login") {
        await api.authLogin({ username: username.trim(), password });
        setPassword("");
        await onAuthenticated();
        clearSecretsAndClose();
      } else if (mode === "register") {
        const res = await api.authRegister({
          username: username.trim(),
          password,
          display_name: displayName.trim() || username.trim(),
          email: email.trim(),
        });
        setPassword("");
        setInfo(
          res.detail ||
            "Cadastro enviado! Sua conta ficará pendente até a aprovação do administrador."
        );
      } else {
        await api.authResetPassword({
          username: username.trim(),
          code: resetCode.trim(),
          new_password: password,
        });
        setPassword("");
        setResetCode("");
        setMode("login");
        setInfo("Senha redefinida com sucesso. Faça login com a nova senha.");
      }
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "Erro na operação.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      data-testid="auth-modal"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4"
    >
      <div className="w-full max-w-md rounded-xl border border-slate-700 bg-slate-900 p-5 shadow-2xl space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex gap-1 text-xs">
            <button
              type="button"
              onClick={() => { setMode("login"); setErr(null); setInfo(null); }}
              className={`flex items-center gap-1 rounded px-2.5 py-1.5 font-medium ${
                mode === "login" ? "bg-sky-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              <LogIn className="h-3.5 w-3.5" /> Entrar
            </button>
            <button
              type="button"
              onClick={() => { setMode("register"); setErr(null); setInfo(null); }}
              className={`flex items-center gap-1 rounded px-2.5 py-1.5 font-medium ${
                mode === "register" ? "bg-sky-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              <UserPlus className="h-3.5 w-3.5" /> Cadastrar
            </button>
            <button
              type="button"
              onClick={() => { setMode("reset"); setErr(null); setInfo(null); }}
              className={`flex items-center gap-1 rounded px-2.5 py-1.5 font-medium ${
                mode === "reset" ? "bg-sky-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              <KeyRound className="h-3.5 w-3.5" /> Redefinir
            </button>
          </div>
          <button
            type="button"
            onClick={clearSecretsAndClose}
            className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-white"
            aria-label="Fechar"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {err && (
          <div className="rounded border border-red-700/70 bg-red-950/60 px-3 py-2 text-xs text-red-200">
            {err}
          </div>
        )}
        {info && (
          <div className="rounded border border-emerald-700/70 bg-emerald-950/60 px-3 py-2 text-xs text-emerald-200">
            {info}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-3">
          <div>
            <label className="text-xs text-slate-300">Usuário</label>
            <input
              type="text"
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
            />
          </div>

          {mode === "register" && (
            <>
              <div>
                <label className="text-xs text-slate-300">Nome de exibição</label>
                <input
                  type="text"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
                />
              </div>
              <div>
                <label className="text-xs text-slate-300">E-mail (opcional)</label>
                <input
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
                />
              </div>
            </>
          )}

          {mode === "reset" && (
            <div>
              <label className="text-xs text-slate-300">Código de redefinição (fornecido pelo admin)</label>
              <input
                type="text"
                required
                value={resetCode}
                onChange={(e) => setResetCode(e.target.value)}
                autoComplete="one-time-code"
                className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-3 py-1.5 font-mono text-sm text-slate-100"
              />
            </div>
          )}

          <div>
            <label className="text-xs text-slate-300">
              {mode === "reset" ? "Nova senha (mínimo 8 caracteres)" : "Senha"}
            </label>
            <input
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete={mode === "login" ? "current-password" : "new-password"}
              className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
            />
          </div>

          <button
            type="submit"
            disabled={busy}
            className="w-full rounded bg-sky-600 py-2 text-sm font-medium text-white hover:bg-sky-500 disabled:opacity-50"
          >
            {busy
              ? "Aguarde..."
              : mode === "login"
                ? "Entrar"
                : mode === "register"
                  ? "Solicitar Cadastro"
                  : "Redefinir Senha"}
          </button>
        </form>
      </div>
    </div>
  );
}

interface ChangePasswordModalProps {
  open: boolean;
  onClose: () => void;
}

export function ChangePasswordModal({ open, onClose }: ChangePasswordModalProps) {
  const [curPass, setCurPass] = useState("");
  const [newPass, setNewPass] = useState("");
  const [confirm, setConfirm] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [okMsg, setOkMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!open) return null;

  function closeClean() {
    setCurPass("");
    setNewPass("");
    setConfirm("");
    setErr(null);
    setOkMsg(null);
    onClose();
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
    setOkMsg(null);
    if (newPass.length < 8) {
      setErr("A nova senha deve ter pelo menos 8 caracteres.");
      return;
    }
    if (newPass !== confirm) {
      setErr("As senhas não conferem.");
      return;
    }
    setBusy(true);
    try {
      await api.authChangePassword({ current_password: curPass, new_password: newPass });
      setCurPass("");
      setNewPass("");
      setConfirm("");
      setOkMsg("Senha alterada com sucesso. Outras sessões foram encerradas.");
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "Erro ao alterar senha.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4">
      <form
        onSubmit={handleSubmit}
        className="w-full max-w-sm rounded-xl border border-slate-700 bg-slate-900 p-5 shadow-2xl space-y-3"
      >
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold text-slate-100">Trocar senha</h3>
          <button type="button" onClick={closeClean} className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-white">
            <X className="h-4 w-4" />
          </button>
        </div>
        {err && <div className="rounded border border-red-700/70 bg-red-950/60 px-2.5 py-1.5 text-xs text-red-200">{err}</div>}
        {okMsg && <div className="rounded border border-emerald-700/70 bg-emerald-950/60 px-2.5 py-1.5 text-xs text-emerald-200">{okMsg}</div>}
        <div>
          <label className="text-xs text-slate-300">Senha atual</label>
          <input
            type="password"
            required
            value={curPass}
            onChange={(e) => setCurPass(e.target.value)}
            autoComplete="current-password"
            className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
          />
        </div>
        <div>
          <label className="text-xs text-slate-300">Nova senha</label>
          <input
            type="password"
            required
            value={newPass}
            onChange={(e) => setNewPass(e.target.value)}
            autoComplete="new-password"
            className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
          />
        </div>
        <div>
          <label className="text-xs text-slate-300">Confirmar nova senha</label>
          <input
            type="password"
            required
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            autoComplete="new-password"
            className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
          />
        </div>
        <button
          type="submit"
          disabled={busy}
          className="w-full rounded bg-sky-600 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50"
        >
          {busy ? "Salvando..." : "Atualizar senha"}
        </button>
      </form>
    </div>
  );
}
