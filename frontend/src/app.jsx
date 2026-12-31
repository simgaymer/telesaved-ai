// The web interface. After a change run "npm run build", which writes frontend/static/app.js:
// browsers only get that file, and CI fails if it doesn't match this one.
import * as React from "react";
import { createRoot } from "react-dom/client";

  const { useEffect, useRef, useState, useCallback } = React;

  /* ─────────── helpers ─────────── */
  class AuthError extends Error { constructor(msg) { super(msg); this.name = "AuthError"; } }

  async function api(url, opts = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      ...opts,
    });
    const ct = res.headers.get("content-type") || "";
    const body = ct.includes("application/json") ? await res.json() : await res.text();
    if (res.status === 401) throw new AuthError(body?.error || "Session expired");
    if (res.status === 423) window.dispatchEvent(new Event("telesaved-locked"));
    if (!res.ok) throw new Error(body?.error || body || "Request failed");
    return body;
  }

  function useInterval(cb, delay) {
    const saved = useRef(cb);
    useEffect(() => { saved.current = cb; }, [cb]);
    useEffect(() => {
      if (delay == null) return;
      const id = setInterval(() => saved.current(), delay);
      return () => clearInterval(id);
    }, [delay]);
  }

  function fmt(seconds) {
    if (!seconds) return "—";
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = Math.floor(seconds % 60);
    return h ? `${h}:${String(m).padStart(2,"0")}:${String(s).padStart(2,"0")}`
             : `${m}:${String(s).padStart(2,"0")}`;
  }

  const LEGAL = "TeleSaved AI is a personal media archiving tool. Compliance with all applicable laws governing the downloading, possession, and use of content — including copyright, obscenity, and any other relevant statutes in your jurisdiction — is solely the responsibility of the user.";

  /* ─────────── Sidebar ─────────── */
  function Sidebar({ view, setView, adminTab, setAdminTab, currentUser, localUsername, onLogout, onLock, onToast, permissions }) {
    const [changingPassword, setChangingPassword] = useState(false);
    const canManageSecurity = (permissions || []).some(p => p === "*" || p === "security.manage");
    const nav = (v, icon, label) => (
      <button className={`nav-item ${view === v ? "active" : ""}`} onClick={() => setView(v)}>
        <span className="ni">{icon}</span>{label}
      </button>
    );
    const adm = (t, icon, label) => (
      <button
        className={`nav-item ${view === "admin" && adminTab === t ? "active" : ""}`}
        onClick={() => { setView("admin"); setAdminTab(t); }}
        style={{paddingLeft:22}}
      >
        <span className="ni">{icon}</span>{label}
      </button>
    );
    return (<>
      {/* Not inside .sidebar: the page's top bar would cover it. */}
      {changingPassword && (
        <PasswordModal title="Change your password" username={localUsername} askCurrent
          note="This signs you out on all your other devices."
          onSave={async (current, next) => {
            await api("/api/auth/password", { method: "POST", body: JSON.stringify({ current_password: current, new_password: next }) });
            onToast("Password changed");
          }}
          onClose={() => setChangingPassword(false)} />
      )}
      <div className="sidebar">
        <div className="brand">
          <div className="brand-badge">T</div>
          <div><div className="brand-name">TeleSaved AI</div><div className="brand-ver">v5.3.0</div></div>
        </div>

        <div className="nav-section">
          <div className="nav-section-label">Library</div>
          {nav("library",    "📚", "Library")}
          {nav("watch-later","🕐", "Watch Later")}
          {nav("personal",   "⭐", "Personal")}
          {nav("collections","📂", "Collections")}
          {nav("trash",      "🗑", "Trash")}
        </div>

        <div className="nav-section">
          <div className="nav-section-label">Downloads</div>
          {nav("downloads",  "⬇", "Downloads")}
          {nav("jobs",       "⚙", "Jobs")}
        </div>

        <div className="nav-section">
          <div className="nav-section-label">Administration</div>
          {adm("dashboard",  "📊", "Dashboard")}
          {adm("sources",    "📡", "Sources")}
          {adm("review",     "🔍", "Review Studio")}
          {adm("tags",       "🏷", "Tag Management")}
          {adm("users",      "👥", "Users & Groups")}
          {canManageSecurity && adm("identity", "🔐", "Identity")}
          {adm("system",     "🔧", "System")}
          {adm("logs",       "📋", "Logs")}
        </div>

        <div className="user-block">
          {currentUser && <div className="user-name">Signed in as <strong>{currentUser}</strong></div>}
          <a className="nav-item" href="https://github.com/simgaymer/telesaved-ai/blob/main/CHANGELOG.md" target="_blank" rel="noreferrer" style={{fontSize:12,color:"var(--muted)"}}>
            <span className="ni">📋</span>What's new in v5.3.0
          </a>
          {localUsername && (
            <button className="nav-item" onClick={() => setChangingPassword(true)}>
              <span className="ni">🔑</span>Change password
            </button>
          )}
          {onLock && (
            <button className="nav-item" onClick={onLock}>
              <span className="ni">🔒</span>Lock
            </button>
          )}
          <button className="nav-item" style={{color:"var(--danger)"}} onClick={onLogout}>
            <span className="ni">🚪</span>Sign Out
          </button>
        </div>
      </div>
    </>);
  }

  /* ─────────── Pagination ─────────── */
  function Pagination({ page, totalPages, onChange }) {
    if (totalPages <= 1) return null;
    const btns = [];
    if (page > 1) { btns.push(<button key="p" className="page-btn" onClick={() => onChange(page-1)}>‹</button>); }
    const lo = Math.max(1, page-2), hi = Math.min(totalPages, page+2);
    for (let p=lo; p<=hi; p++) btns.push(
      <button key={p} className={`page-btn ${p===page?"active":""}`} onClick={() => onChange(p)}>{p}</button>
    );
    if (page < totalPages) { btns.push(<button key="n" className="page-btn" onClick={() => onChange(page+1)}>›</button>); }
    return <div className="pagination">{btns}</div>;
  }

  /* ─────────── VideoCard ─────────── */
  function VideoCard({ item, onOpen, selected, onSelect, onDelete }) {
    const [src, setSrc] = useState(item.thumb_url);
    return (
      <div className={`vcard ${selected ? "selected" : ""}`} onClick={() => onOpen(item.path)}>
        <input className="vcard-select" type="checkbox" checked={selected}
          onClick={e => e.stopPropagation()}
          onChange={() => onSelect(item.path)} />
        {!item.exists && <span className="missing-badge">Missing</span>}
        <div className="vcard-thumb">
          <img src={src} loading="lazy" alt={item.filename}
            onMouseEnter={() => setSrc(item.preview_url)}
            onMouseLeave={() => setSrc(item.thumb_url)}
            onError={() => setSrc("")} />
          <div className="vcard-overlay">
            <div className="vcard-overlay-actions" onClick={e => e.stopPropagation()}>
              <a className="btn btn-secondary btn-sm" href={item.playback_url || item.file_url} target="_blank" rel="noreferrer">▶ Open</a>
              <button className="btn btn-danger btn-sm" onClick={() => onDelete(item.path)}>Delete</button>
            </div>
          </div>
        </div>
        <div className="vcard-body">
          <div className="vcard-title" title={item.filename}>{item.filename}</div>
          <div className="vcard-meta">
            <span>{item.size_human || "—"}</span>
            <span>{fmt(item.duration)}</span>
            {item.audio_language && <span>🗣 {item.audio_language}</span>}
            {item.display_tags && item.display_tags.length > 0 && <span>{item.display_tags[0]}</span>}
          </div>
          <div className="vcard-tags">
            {(item.tags || []).slice(0,4).map(t => <span key={t} className="chip">{t}</span>)}
          </div>
        </div>
      </div>
    );
  }

  /* ─────────── ListRow ─────────── */
  function ListRow({ item, onOpen, selected, onSelect, onDelete }) {
    const [src, setSrc] = useState(item.thumb_url);
    return (
      <tr onClick={() => onOpen(item.path)} style={{cursor:"pointer"}}>
        <td onClick={e => e.stopPropagation()}>
          <input type="checkbox" checked={selected} onChange={() => onSelect(item.path)} style={{accentColor:"var(--accent)"}} />
        </td>
        <td>
          <div className="list-file-cell">
            <img className="list-thumb" src={src} loading="lazy" alt={item.filename}
              onMouseEnter={() => setSrc(item.preview_url)}
              onMouseLeave={() => setSrc(item.thumb_url)}
              onError={() => setSrc("")} />
            <div>
              <div className="list-fname">{item.filename}</div>
              <div className="list-path">{item.path}</div>
            </div>
          </div>
        </td>
        <td>{item.size_human || "—"}</td>
        <td>{fmt(item.duration)}</td>
        <td>{item.date || "—"}</td>
        <td>{item.audio_language || "—"}</td>
        <td>{(item.tags||[]).slice(0,3).map(t => <span key={t} className="chip" style={{marginRight:3}}>{t}</span>)}</td>
        <td>{item.final_score != null ? item.final_score.toFixed(3) : "—"}</td>
        <td onClick={e => e.stopPropagation()}>
          <div style={{display:"flex",gap:5}}>
            <a className="btn btn-secondary btn-sm" href={item.playback_url || item.file_url} target="_blank" rel="noreferrer">▶</a>
            <button className="btn btn-danger btn-sm" onClick={() => onDelete(item.path)}>Del</button>
          </div>
        </td>
      </tr>
    );
  }

  function SortTh({ col, label, sortBy, setSortBy, sortDir, setSortDir }) {
    const active = sortBy === col;
    function click() {
      if (active) setSortDir(d => d === "asc" ? "desc" : "asc");
      else { setSortBy(col); setSortDir("asc"); }
    }
    return (
      <th className="sortable" onClick={click}>
        {label}
        <span className="sort-arrow">{active ? (sortDir === "asc" ? "▲" : "▼") : "⇅"}</span>
      </th>
    );
  }

  /* ─────────── SetupCodeField ─────────── */
  function SetupCodeField({ value, onChange }) {
    return (
      <div>
        <label className="field-label" htmlFor="setup-code">Setup code</label>
        <input id="setup-code" className="field" type="text" value={value} onChange={e => onChange(e.target.value)} placeholder="ABCDE-FGHJK" autoComplete="off" autoCapitalize="characters" spellCheck={false} />
        <div style={{fontSize:12,color:"var(--muted)",margin:"6px 0 12px",lineHeight:1.5}}>
          This proves the server is yours. To see the code, run this on the server:
          <code style={{display:"block",marginTop:4,userSelect:"all",overflowWrap:"anywhere"}}>{'sudo journalctl -u telesaved | grep "Setup code:" | tail -1'}</code>
        </div>
      </div>
    );
  }

  /* ─────────── SetupWizard ─────────── */
  function SetupWizard({ onComplete }) {
    const [step, setStep] = useState(1);
    const [form, setForm] = useState({ api_id: "", api_hash: "", phone: "", base_path: "/opt/telesaved/media", admin_user: "", admin_pass: "", setup_code: "" });
    const [err, setErr] = useState("");
    const [loading, setLoading] = useState(false);
    const [hasAccount, setHasAccount] = useState(false); // left by an earlier, unfinished attempt
    const set = (k, v) => setForm(f => ({ ...f, [k]: v }));

    useEffect(() => {
      api("/api/setup/status").then(s => s.base_path && set("base_path", s.base_path)).catch(() => {});
      api("/api/auth/status").then(a => setHasAccount(!a.bootstrap_required)).catch(() => {});
    }, []);

    async function validateTelegram() {
      setErr(""); setLoading(true);
      try {
        const r = await api("/api/setup/validate-telegram", {
          method: "POST",
          body: JSON.stringify({ api_id: parseInt(form.api_id), api_hash: form.api_hash, phone: form.phone }),
        });
        if (r && r.ok) setStep(3);
        else setErr(r?.error || "Validation failed");
      } catch (e) { setErr(e.message); }
      setLoading(false);
    }

    async function finish() {
      setErr(""); setLoading(true);
      try {
        // Only an admin may save the settings, so the account comes first. If an earlier attempt
        // already created it, sign in with it instead.
        const auth = await api("/api/auth/status");
        await api(auth.bootstrap_required ? "/api/auth/bootstrap" : "/api/auth/login", {
          method: "POST",
          body: JSON.stringify({ username: form.admin_user, password: form.admin_pass, ...(auth.bootstrap_required && { setup_code: form.setup_code }) }),
        });
        setHasAccount(true);
        const saved = await api("/api/setup/save", {
          method: "POST",
          body: JSON.stringify({
            api_id: parseInt(form.api_id), api_hash: form.api_hash,
            base_path: form.base_path,
          }),
        });
        onComplete(saved);
        return;
      } catch (e) { setErr(e.message); }
      setLoading(false);
    }

    const steps = ["Welcome", "Credentials", "Vault", "Admin"];
    return (
      <div className="wizard-overlay">
        <div className="wizard-card">
          <div className="wizard-steps">
            {steps.map((s, i) => (
              <React.Fragment key={i}>
                <div className={`wizard-dot ${step > i+1 ? "done" : step === i+1 ? "active" : ""}`}>{step > i+1 ? "✓" : i+1}</div>
                {i < steps.length-1 && <div className="wizard-line" />}
              </React.Fragment>
            ))}
          </div>
          <div className="wizard-step-label">Step {step} of {steps.length} — {steps[step-1]}</div>

          {step === 1 && (
            <div>
              <div style={{fontSize:22,fontWeight:800,marginBottom:8}}>Welcome to TeleSaved AI</div>
              <div className="wizard-legal">{LEGAL}</div>
              <div style={{marginTop:16,color:"var(--muted)",fontSize:13}}>You'll need your Telegram API credentials (api_id and api_hash from my.telegram.org) to continue.</div>
              <button className="btn btn-primary" style={{marginTop:24,width:"100%"}} onClick={() => setStep(2)}>Get Started →</button>
            </div>
          )}

          {step === 2 && (
            <div>
              <div style={{fontWeight:700,marginBottom:16}}>Telegram Credentials</div>
              <label className="field-label">API ID</label>
              <input className="field" type="number" value={form.api_id} onChange={e => set("api_id", e.target.value)} placeholder="12345678" />
              <label className="field-label">API Hash</label>
              <input className="field" type="text" value={form.api_hash} onChange={e => set("api_hash", e.target.value)} placeholder="abc123..." />
              <label className="field-label">Phone Number</label>
              <input className="field" type="text" value={form.phone} onChange={e => set("phone", e.target.value)} placeholder="+1234567890" />
              {err && <div className="form-error">{err}</div>}
              <div style={{display:"flex",gap:8,marginTop:16}}>
                <button className="btn btn-secondary" onClick={() => setStep(1)}>← Back</button>
                <button className="btn btn-primary" style={{flex:1}} onClick={validateTelegram} disabled={loading || !form.api_id || !form.api_hash || !form.phone}>
                  {loading ? <span className="wizard-spinner" /> : "Validate & Continue →"}
                </button>
              </div>
              <div style={{textAlign:"center",marginTop:10}}>
                <button
                  className="btn btn-secondary btn-sm"
                  style={{fontSize:11,opacity:0.65,padding:"3px 10px"}}
                  disabled={loading || !form.api_id || !form.api_hash}
                  onClick={() => { setErr(""); setStep(3); }}
                  title="Use this only on air-gapped or offline systems. Telegram sync will be unavailable until credentials are validated."
                >
                  Skip validation (offline / air-gapped) →
                </button>
              </div>
            </div>
          )}

          {step === 3 && (
            <div>
              <div style={{fontWeight:700,marginBottom:16}}>Vault Path</div>
              <label className="field-label">Media Storage Path</label>
              <input className="field" type="text" value={form.base_path} onChange={e => set("base_path", e.target.value)} />
              {err && <div className="form-error">{err}</div>}
              <div style={{display:"flex",gap:8,marginTop:16}}>
                <button className="btn btn-secondary" onClick={() => setStep(2)}>← Back</button>
                <button className="btn btn-primary" style={{flex:1}} onClick={() => { setErr(""); setStep(4); }} disabled={!form.base_path}>Next →</button>
              </div>
            </div>
          )}

          {step === 4 && (
            <div>
              <div style={{fontWeight:700,marginBottom:16}}>{hasAccount ? "Sign In as Admin" : "Create Admin Account"}</div>
              {hasAccount && <div style={{fontSize:12,color:"var(--muted)",marginBottom:12}}>This server already has an admin account. Sign in with it to save your settings.</div>}
              <label className="field-label">Username</label>
              <input className="field" type="text" value={form.admin_user} onChange={e => set("admin_user", e.target.value)} placeholder="admin" autoComplete="username" />
              <label className="field-label">Password</label>
              <input className="field" type="password" value={form.admin_pass} onChange={e => set("admin_pass", e.target.value)} autoComplete="new-password" />
              {!hasAccount && <SetupCodeField value={form.setup_code} onChange={v => set("setup_code", v)} />}
              {err && <div className="form-error">{err}</div>}
              <div style={{display:"flex",gap:8,marginTop:16}}>
                <button className="btn btn-secondary" onClick={() => setStep(3)}>← Back</button>
                <button className="btn btn-primary" style={{flex:1}} onClick={finish} disabled={loading || !form.admin_user || !form.admin_pass || (!hasAccount && !form.setup_code.trim())}>
                  {loading ? <span className="wizard-spinner" /> : "Complete Setup ✓"}
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    );
  }

  /* ─────────── SetupRestart ─────────── */
  // Shown once the wizard has saved: the settings take effect when the service restarts.
  function SetupRestart({ accountsKept, onReady }) {
    useInterval(async () => {
      try {
        const h = await api("/api/health");
        if (!h.restart_required) onReady();
      } catch {} // the server is restarting
    }, 3000);
    const cmd = {display:"block",background:"var(--bg)",padding:"8px 10px",borderRadius:6,margin:"6px 0 14px",userSelect:"all"};
    return (
      <div className="wizard-overlay">
        <div className="wizard-card">
          <div style={{fontSize:22,fontWeight:800,marginBottom:12}}>Settings saved</div>
          <div style={{fontSize:13,lineHeight:1.6}}>
            <div>To finish, connect your Telegram account. Run this on the server; it also restarts TeleSaved:</div>
            <code style={cmd}>sudo telesaved-telegram-login</code>
            <div>To connect Telegram later, or if you didn't install the Debian package, restart TeleSaved instead:</div>
            <code style={cmd}>sudo systemctl restart telesaved</code>
            {accountsKept && <div style={{color:"var(--warning)",marginBottom:14}}>The folder you chose already has TeleSaved accounts. After the restart, sign in with one of those.</div>}
            <div style={{color:"var(--muted)"}}>This page continues by itself after the restart.</div>
          </div>
        </div>
      </div>
    );
  }

  /* ─────────── LockScreen (privacy PIN) ─────────── */
  function LockScreen({ onUnlocked, onLogout }) {
    const [pin, setPin] = useState("");
    const [password, setPassword] = useState("");
    const [err, setErr] = useState("");
    const [passwordErr, setPasswordErr] = useState("");
    const [note, setNote] = useState("");
    const [busy, setBusy] = useState(false);
    const [canClear, setCanClear] = useState(false);
    const [until, setUntil] = useState(0);
    const [now, setNow] = useState(Date.now());
    const wait = Math.max(0, Math.ceil((until - now) / 1000));

    async function refresh() {
      try {
        const { privacy } = await api("/api/privacy/status");
        if (privacy.unlocked) { onUnlocked(); return; }
        setCanClear(privacy.can_clear_lockout);
        setNow(Date.now());
        setUntil(Date.now() + privacy.retry_after * 1000);
      } catch (e) {
        if (e instanceof AuthError) onUnlocked();  // signed out meanwhile: shows the sign-in page
        else setErr(e.message);
      }
    }
    useEffect(() => { refresh(); }, []);
    useInterval(() => setNow(Date.now()), wait > 0 ? 500 : null);

    async function send(e, url, body, showError, success) {
      e.preventDefault();
      setErr(""); setPasswordErr(""); setNote(""); setBusy(true);
      try { await api(url, { method: "POST", body: JSON.stringify(body) }); setNote(success); }
      catch (e2) { showError(e2.message); }
      setPin(""); setPassword("");
      await refresh();
      setBusy(false);
    }

    return (
      <div style={{minHeight:"100vh",display:"flex",alignItems:"center",justifyContent:"center",background:"var(--bg)"}}>
        <div className="login-card">
          <div style={{textAlign:"center",marginBottom:24}}>
            <div style={{fontSize:36,marginBottom:8}}>🔒</div>
            <div style={{fontWeight:800,fontSize:20}}>TeleSaved is locked</div>
          </div>
          <form onSubmit={e => send(e, "/api/privacy/unlock", { pin }, setErr, "")}>
            <label className="field-label" htmlFor="privacy-pin">PIN</label>
            <input id="privacy-pin" className="field" type="password" inputMode="numeric" autoComplete="off" autoFocus
              value={pin} onChange={e => setPin(e.target.value)} disabled={wait > 0} />
            {wait > 0
              ? <div className="form-error" style={{marginTop:8}} role="status">Too many wrong PINs. Try again in {fmt(wait)}.</div>
              : err && <div className="form-error" style={{marginTop:8}}>{err}</div>}
            {note && <div style={{marginTop:8,fontSize:13}}>{note}</div>}
            <button className="btn btn-primary" style={{width:"100%",marginTop:16}} type="submit" disabled={busy || !pin || wait > 0}>Unlock</button>
          </form>
          {wait > 0 && canClear && (
            <form style={{marginTop:20}} onSubmit={e => send(e, "/api/privacy/clear-lockout", { password },
              setPasswordErr, "You can try the PIN again.")}>
              <label className="field-label" htmlFor="privacy-password">Your TeleSaved password, to try the PIN again now</label>
              <input id="privacy-password" className="field" type="password" autoComplete="current-password"
                value={password} onChange={e => setPassword(e.target.value)} />
              {passwordErr && <div className="form-error" style={{marginTop:8}}>{passwordErr}</div>}
              <button className="btn btn-secondary" style={{width:"100%",marginTop:8}} type="submit" disabled={busy || !password}>End the wait</button>
            </form>
          )}
          <button className="btn btn-secondary btn-sm" style={{width:"100%",marginTop:20}} onClick={onLogout}>Sign Out</button>
        </div>
      </div>
    );
  }

  // Locks after `minutes` without activity in any tab. A playing video counts as activity.
  // The server can't tell by itself: an open page keeps sending requests.
  function useIdleLock(minutes, onIdle) {
    const idle = useRef(onIdle);
    useEffect(() => { idle.current = onIdle; });
    useEffect(() => {
      if (!minutes) return;
      const KEY = "telesaved_last_active";
      let last = 0;
      const active = () => {
        if (Date.now() - last < 1000) return;
        last = Date.now();
        try { localStorage.setItem(KEY, String(last)); } catch {}
      };
      const check = () => {
        if ([...document.querySelectorAll("video")].some(v => !v.paused && !v.ended)) active();
        let shared = 0;
        try { shared = Number(localStorage.getItem(KEY)) || 0; } catch {}
        if (Date.now() - Math.max(last, shared) >= minutes * 60000) idle.current();
      };
      const events = ["pointerdown", "pointermove", "keydown", "wheel", "touchstart"];
      active();
      events.forEach(name => window.addEventListener(name, active, { passive: true }));
      const timer = setInterval(check, 5000);
      return () => {
        clearInterval(timer);
        events.forEach(name => window.removeEventListener(name, active));
      };
    }, [minutes]);
  }

  /* ─────────── LoginPage ─────────── */
  const SSO_LOGIN_ERRORS = {
    state: "Your sign-in attempt expired or was already used. Please try again.",
    token: "The identity provider's response could not be verified. Please try again or ask an administrator.",
    exchange: "Sign-in could not be completed with the identity provider. Please try again.",
    access_denied: "Sign-in was cancelled or denied at the identity provider.",
    conflict: "A local TeleSaved account already uses this username. Ask an administrator.",
    not_provisioned: "Your account has not been set up in TeleSaved yet. Ask an administrator.",
    disabled: "Your TeleSaved account is disabled.",
    oidc_disabled: "Single sign-on is not enabled.",
    config: "Single sign-on is not configured correctly. Ask an administrator.",
    claims: "The identity provider did not send a usable username.",
    bootstrap: "Create the first Admin account before using single sign-on.",
  };
  function takeLoginError() {
    // Read ?login_error= once (set by the OIDC callback) and drop it from the URL.
    try {
      const params = new URLSearchParams(window.location.search);
      const code = params.get("login_error");
      if (!code) return "";
      params.delete("login_error");
      const qs = params.toString();
      window.history.replaceState(null, "", window.location.pathname + (qs ? "?" + qs : "") + window.location.hash);
      return SSO_LOGIN_ERRORS[code] || "Single sign-on failed. Please try again or ask an administrator.";
    } catch { return ""; }
  }
  function LoginPage({ bootstrapRequired, onLogin, oidc }) {
    const [user, setUser] = useState("");
    const [pass, setPass] = useState("");
    const [setupCode, setSetupCode] = useState("");
    const [err, setErr] = useState(() => takeLoginError());
    const [loading, setLoading] = useState(false);
    const showSso = !bootstrapRequired && oidc && oidc.enabled;

    async function submit(e) {
      e.preventDefault();
      setErr(""); setLoading(true);
      try {
        const r = await api(bootstrapRequired ? "/api/auth/bootstrap" : "/api/auth/login", {
          method: "POST",
          body: JSON.stringify({ username: user, password: pass, ...(bootstrapRequired && { setup_code: setupCode }) }),
        });
        if (r && r.ok) onLogin(r.user || user);
        else setErr(r?.error || "Invalid credentials");
      } catch (e2) { setErr(e2.message); }
      setLoading(false);
    }

    return (
      <div style={{minHeight:"100vh",display:"flex",alignItems:"center",justifyContent:"center",background:"var(--bg)"}}>
        <div className="login-card">
          <div style={{textAlign:"center",marginBottom:24}}>
            <div style={{width:48,height:48,borderRadius:12,background:"linear-gradient(135deg,var(--accent),var(--accent-2))",display:"flex",alignItems:"center",justifyContent:"center",fontWeight:800,fontSize:20,margin:"0 auto 12px"}}>T</div>
            <div style={{fontWeight:800,fontSize:20}}>TeleSaved AI</div>
            {bootstrapRequired && <div style={{color:"var(--warning)",fontSize:12,marginTop:4}}>First run — create your admin account</div>}
          </div>
          <form onSubmit={submit}>
            <label className="field-label">Username</label>
            <input className="field" type="text" value={user} onChange={e => setUser(e.target.value)} autoComplete="username" autoFocus />
            <label className="field-label">Password</label>
            <input className="field" type="password" value={pass} onChange={e => setPass(e.target.value)} autoComplete={bootstrapRequired ? "new-password" : "current-password"} />
            {bootstrapRequired && <SetupCodeField value={setupCode} onChange={setSetupCode} />}
            {err && <div className="form-error" style={{marginTop:8}}>{err}</div>}
            <button className="btn btn-primary" style={{width:"100%",marginTop:16}} type="submit" disabled={loading || !user || !pass || (bootstrapRequired && !setupCode.trim())}>
              {loading ? "Signing in…" : bootstrapRequired ? "Create Account & Sign In" : "Sign In"}
            </button>
          </form>
          {showSso && (
            <div style={{marginTop:16}}>
              <div style={{display:"flex",alignItems:"center",gap:10,color:"var(--muted)",fontSize:12,margin:"4px 0 12px"}}>
                <div style={{flex:1,borderTop:"1px solid var(--border)"}} />or<div style={{flex:1,borderTop:"1px solid var(--border)"}} />
              </div>
              <a className="btn btn-secondary" style={{width:"100%",display:"block",textAlign:"center",textDecoration:"none",boxSizing:"border-box"}} href="/api/auth/oidc/login">
                {oidc.button_label || "Sign in with SSO"}
              </a>
            </div>
          )}
        </div>
      </div>
    );
  }

  /* ─────────── PasswordModal ─────────── */
  function PasswordModal({ title, note, username, askCurrent, onSave, onClose }) {
    const [current, setCurrent] = useState("");
    const [next, setNext] = useState("");
    const [repeat, setRepeat] = useState("");
    const [err, setErr] = useState("");
    const [saving, setSaving] = useState(false);
    async function submit(e) {
      e.preventDefault();
      if (next !== repeat) { setErr("The two new passwords don't match"); return; }
      setErr(""); setSaving(true);
      try { await onSave(current, next); }
      catch (e2) { setErr(e2.message); setSaving(false); return; }
      onClose();
    }
    return (
      <div style={{position:"fixed",inset:0,background:"rgba(0,0,0,0.6)",display:"flex",alignItems:"center",justifyContent:"center",zIndex:9000}}>
        <form className="login-card" role="dialog" aria-modal="true" aria-label={title} onSubmit={submit}>
          <div style={{fontWeight:800,fontSize:18,marginBottom:6}}>{title}</div>
          <div style={{fontSize:13,color:"var(--muted)"}}>{note}</div>
          {/* Tells password managers which account this is. */}
          <input type="text" autoComplete="username" value={username} readOnly hidden />
          {askCurrent && <>
            <label className="field-label" htmlFor="password-current">Current password</label>
            <input id="password-current" className="field" type="password" autoComplete="current-password" autoFocus
              value={current} onChange={e => setCurrent(e.target.value)} />
          </>}
          <label className="field-label" htmlFor="password-new">New password (at least 8 characters)</label>
          <input id="password-new" className="field" type="password" autoComplete="new-password" autoFocus={!askCurrent}
            value={next} onChange={e => setNext(e.target.value)} />
          <label className="field-label" htmlFor="password-repeat">Repeat the new password</label>
          <input id="password-repeat" className="field" type="password" autoComplete="new-password"
            value={repeat} onChange={e => setRepeat(e.target.value)} />
          {err && <div className="form-error" style={{marginTop:8}} role="alert">{err}</div>}
          <div style={{display:"flex",gap:10,justifyContent:"flex-end",marginTop:20}}>
            <button className="btn btn-secondary" type="button" onClick={onClose}>Cancel</button>
            <button className="btn btn-primary" type="submit" disabled={saving || (askCurrent && !current) || !next || !repeat}>Save password</button>
          </div>
        </form>
      </div>
    );
  }

  /* ─────────── ConfirmModal ─────────── */
  function ConfirmModal({ message, onConfirm, onCancel, confirmLabel, confirmClass }) {
    return (
      <div style={{position:"fixed",inset:0,background:"rgba(0,0,0,0.6)",display:"flex",alignItems:"center",justifyContent:"center",zIndex:9000}}>
        <div style={{background:"var(--panel)",borderRadius:"var(--radius-lg)",padding:"28px 32px",maxWidth:380,width:"90%",boxShadow:"var(--shadow)"}}>
          <div style={{marginBottom:20,lineHeight:1.6}}>{message}</div>
          <div style={{display:"flex",gap:10,justifyContent:"flex-end"}}>
            <button className="btn btn-secondary" onClick={onCancel}>Cancel</button>
            <button className={`btn ${confirmClass || "btn-danger"}`} onClick={onConfirm}>{confirmLabel || "Delete"}</button>
          </div>
        </div>
      </div>
    );
  }

  /* ─────────── Toast ─────────── */
  function Toast({ message, type, onDismiss }) {
    useEffect(() => { if (!message) return; const t = setTimeout(onDismiss, 4000); return () => clearTimeout(t); }, [message]);
    if (!message) return null;
    const bg = type === "error" ? "var(--danger)" : type === "warning" ? "var(--warning)" : "var(--success)";
    return (
      <div style={{position:"fixed",bottom:24,right:24,background:bg,color:"#fff",padding:"10px 18px",borderRadius:8,zIndex:9999,boxShadow:"var(--shadow)",cursor:"pointer"}} onClick={onDismiss}>
        {message}
      </div>
    );
  }

  /* ─────────── ItemDetailPage ─────────── */
  function ItemDetailPage({ path, onBack, onToast, permissions }) {
    const [item, setItem] = useState(null);
    const [loading, setLoading] = useState(true);
    const [notFound, setNotFound] = useState(false);
    const [tab, setTab] = useState("tags");
    const [tagInput, setTagInput] = useState("");
    const [saving, setSaving] = useState(false);
    const [audioStatus, setAudioStatus] = useState(null);
    const [analyzeLoading, setAnalyzeLoading] = useState(false);
    const [personalForm, setPersonalForm] = useState({ rating: 0, notes: "", favorite: false });
    const [watchLater, setWatchLater] = useState(false);

    const encoded = encodeURIComponent(path);

    async function load() {
      setLoading(true);
      setNotFound(false);
      try {
        const r = await api(`/api/item/${encoded}`);
        setItem(r);
        setTagInput((r.tags || []).join(", "));
        setPersonalForm({ rating: r.rating || 0, notes: r.notes || "", favorite: r.favorite || false });
        setWatchLater(r.watch_later || false);
        setAudioStatus(r.audio);
      } catch (e) {
        if (e.message && (e.message.includes("404") || e.message.toLowerCase().includes("not found"))) {
          setNotFound(true);
        } else {
          onToast(e.message, "error");
        }
      }
      setLoading(false);
    }

    useEffect(() => { load(); }, [path]);

    async function saveTags() {
      setSaving(true);
      try {
        const tags = tagInput.split(",").map(t => t.trim()).filter(Boolean);
        await api(`/api/item/${encoded}/tags`, { method: "POST", body: JSON.stringify({ tags }) });
        onToast("Tags saved");
        load();
      } catch (e) { onToast(e.message, "error"); }
      setSaving(false);
    }

    const [clearTagsConfirm, setClearTagsConfirm] = React.useState(false);
    async function clearTags() {
      setClearTagsConfirm(false);
      try { await api(`/api/item/${encoded}/tags/clear`, { method: "POST" }); onToast("Tags cleared"); load(); }
      catch (e) { onToast(e.message, "error"); }
    }

    // The backend runs Whisper inside this request and answers when the transcript is ready.
    async function triggerAudio(force = false) {
      setAnalyzeLoading(true);
      try {
        const r = await api(`/api/item/${encoded}/audio/analyze`, { method: "POST", body: JSON.stringify({ force, transcribe: true }) });
        if (r && r.audio) setAudioStatus(r.audio);
        const ts = r && r.audio ? r.audio.transcript_status : "";
        onToast(ts === "complete" ? "Transcript ready" : ts === "no_audio" ? "This video has no audio track" : "Audio analysis finished",
                ts === "complete" || ts === "no_audio" ? undefined : "error");
        load();
      } catch (e) { onToast(e.message, "error"); }
      setAnalyzeLoading(false);
    }

    const [scenesBusy, setScenesBusy] = useState(false);
    async function detectScenes() {
      setScenesBusy(true);
      try {
        const r = await api(`/api/item/${encoded}/scenes`, { method: "POST", body: JSON.stringify({ force: true }) });
        if (r && r.timeline) setItem(it => ({ ...it, scene_timeline: r.timeline }));
        onToast(`${(r.timeline && r.timeline.scene_count) || 0} scenes detected`);
      } catch (e) { onToast(e.message, "error"); }
      setScenesBusy(false);
    }

    const [showAllScores, setShowAllScores] = useState(false);

    async function savePersonal() {
      try {
        // Backend splits these: /personal takes rating+favorite, notes have their own endpoint.
        await api(`/api/item/${encoded}/personal`, { method: "POST", body: JSON.stringify({ rating: personalForm.rating, favorite: personalForm.favorite }) });
        await api(`/api/item/${encoded}/notes`, { method: "POST", body: JSON.stringify({ notes: personalForm.notes }) });
        onToast("Saved");
      } catch (e) { onToast(e.message, "error"); }
    }

    async function toggleWatchLater() {
      try {
        // Backend defaults watch_later to true when omitted, so send the new state explicitly.
        await api(`/api/item/${encoded}/watch-later`, { method: "POST", body: JSON.stringify({ watch_later: !watchLater }) });
        setWatchLater(w => !w);
        onToast(watchLater ? "Removed from Watch Later" : "Added to Watch Later");
      } catch (e) { onToast(e.message, "error"); }
    }

    async function markWatched() {
      try { await api(`/api/item/${encoded}/watched`, { method: "POST" }); onToast("Marked as watched"); load(); }
      catch (e) { onToast(e.message, "error"); }
    }

    async function reprocess() {
      try { await api(`/api/item/${encoded}/reprocess`, { method: "POST" }); onToast("Reprocessing queued"); }
      catch (e) { onToast(e.message, "error"); }
    }

    if (loading) return <div style={{padding:40,textAlign:"center",color:"var(--muted)"}}>Loading…</div>;
    if (notFound || !item) return (
      <div style={{padding:40,textAlign:"center"}}>
        <div style={{fontSize:40,marginBottom:12}}>🔍</div>
        <div style={{fontWeight:700,fontSize:16,marginBottom:8,color:"var(--text)"}}>Item not found</div>
        <div style={{color:"var(--muted)",fontSize:13,marginBottom:20}}>This item may have been deleted or moved to trash.</div>
        <button className="btn btn-secondary btn-sm" onClick={onBack}>← Back to Library</button>
      </div>
    );

    const tabs = ["tags", "audio", "scenes", "similar", "info"];
    const tabLabels = { tags: "Tags", audio: "Audio", scenes: "Scenes", similar: "Similar", info: "Info" };

    return (
      <div style={{padding:24}}>
        <button className="btn btn-secondary btn-sm" onClick={onBack} style={{marginBottom:16}}>← Back</button>

        {/* Hero */}
        <div className="detail-hero">
          <div className="detail-thumb-wrap">
            <img src={item.thumb_url} alt={item.filename} style={{width:"100%",borderRadius:"var(--radius)",display:"block"}} />
          </div>
          <div style={{flex:1,minWidth:0}}>
            <div style={{fontWeight:700,fontSize:17,marginBottom:6,wordBreak:"break-word"}}>{item.filename}</div>
            <div style={{color:"var(--muted)",fontSize:12,marginBottom:12}}>
              <span>{item.size_human}</span> · <span>{fmt(item.duration)}</span>
              {item.source && <> · <span>📡 {item.source}</span></>}
              {item.date && <> · <span>{item.date}</span></>}
            </div>
            <div style={{display:"flex",gap:8,flexWrap:"wrap"}}>
              <a className="btn btn-primary btn-sm" href={item.playback_url || item.file_url} target="_blank" rel="noreferrer">▶ Play</a>
              <button className={`btn btn-sm ${watchLater ? "btn-primary" : "btn-secondary"}`} onClick={toggleWatchLater}>
                {watchLater ? "🕐 In Watch Later" : "🕐 Watch Later"}
              </button>
              <button className="btn btn-secondary btn-sm" onClick={markWatched}>✓ Watched</button>
              <button className="btn btn-secondary btn-sm" onClick={reprocess}>⚙ Reprocess</button>
            </div>
          </div>
        </div>

        {/* Tabs */}
        <div className="detail-tabs">
          {tabs.map(t => (
            <button key={t} className={`detail-tab ${tab === t ? "active" : ""}`} onClick={() => setTab(t)}>{tabLabels[t]}</button>
          ))}
        </div>

        {/* Tab: Tags */}
        {tab === "tags" && (() => {
          // score_map keys are tag names; match case-insensitively so "Movie" finds "movie".
          const scoreByTag = {};
          Object.entries(item.score_map || {}).forEach(([k, v]) => { const n = Number(v); if (!isNaN(n)) scoreByTag[k.toLowerCase()] = n; });
          const pct = n => `${Math.round(Math.max(0, Math.min(1, n)) * 100)}%`;
          const applied = item.tags || [];
          const appliedSet = new Set(applied.map(t => String(t).toLowerCase()));
          const rows = item.score_rows || [];
          const shownRows = showAllScores ? rows : rows.slice(0, 12);
          const draftCount = tagInput.split(",").map(t => t.trim()).filter(Boolean).length;
          return (
          <div style={{marginTop:16}}>
            <div style={{fontSize:12,color:"var(--muted)",marginBottom:6}}>
              Applied tags {item.manual_override && <span className="chip chip-orange" style={{marginLeft:6}}>Manual override</span>}
            </div>
            <div style={{display:"flex",flexWrap:"wrap",gap:6,marginBottom:16}}>
              {applied.length === 0 && <span style={{color:"var(--muted)",fontSize:13}}>No tags yet.</span>}
              {applied.map(t => {
                const s = scoreByTag[String(t).toLowerCase()];
                return (
                  <span key={t} className="chip" title={s != null ? `AI confidence ${pct(s)}` : "Set manually; no AI score"}>
                    {t}<span style={{marginLeft:6,opacity:0.7}}>{s != null ? pct(s) : "manual"}</span>
                  </span>
                );
              })}
            </div>

            {rows.length > 0 && (
              <div style={{marginBottom:16}}>
                <div style={{fontSize:12,color:"var(--muted)",marginBottom:6}}>AI confidence by tag ({rows.length})</div>
                <div style={{display:"grid",gridTemplateColumns:"minmax(90px,180px) 1fr 44px",gap:"4px 10px",alignItems:"center",fontSize:12,maxWidth:560}}>
                  {shownRows.map(r => {
                    const on = appliedSet.has(String(r.tag).toLowerCase());
                    return (
                      <React.Fragment key={r.tag}>
                        <span style={{overflow:"hidden",textOverflow:"ellipsis",whiteSpace:"nowrap",color:on ? "var(--text)" : "var(--muted)",fontWeight:on ? 600 : 400}} title={r.tag}>{r.tag}</span>
                        <div style={{height:6,background:"var(--panel-2)",borderRadius:3,overflow:"hidden"}}>
                          <div style={{height:"100%",width:`${r.score_percent}%`,background:on ? "var(--accent)" : "var(--muted)",opacity:on ? 1 : 0.5}} />
                        </div>
                        <span style={{textAlign:"right",fontVariantNumeric:"tabular-nums"}}>{Math.round(r.score_percent)}%</span>
                      </React.Fragment>
                    );
                  })}
                </div>
                {rows.length > 12 && (
                  <button className="btn btn-secondary btn-sm" style={{marginTop:8}} onClick={() => setShowAllScores(v => !v)}>
                    {showAllScores ? "Show top 12" : `Show all ${rows.length}`}
                  </button>
                )}
                <div style={{fontSize:11,color:"var(--muted)",marginTop:6}}>Bold rows are applied to this video.</div>
              </div>
            )}

            {item.display_tags && item.display_tags.length > 0 && (
              <div style={{marginBottom:12}}>
                <div style={{fontSize:12,color:"var(--muted)",marginBottom:6}}>AI Display Tags</div>
                <div style={{display:"flex",flexWrap:"wrap",gap:6}}>
                  {item.display_tags.map(t => <span key={t} className="chip" style={{background:"var(--accent-glow)",color:"var(--accent)"}}>{t}</span>)}
                </div>
              </div>
            )}
            {item.ai_signals && (
              <div style={{marginBottom:12}}>
                <div style={{fontSize:12,color:"var(--muted)",marginBottom:6}}>AI Signals</div>
                <div style={{display:"flex",flexWrap:"wrap",gap:6}}>
                  {Object.entries(item.ai_signals).filter(([,v]) => v).map(([k,v]) => (
                    <span key={k} className="chip">{k}: {Array.isArray(v) ? v.join(", ") : v}</span>
                  ))}
                </div>
              </div>
            )}
            <div style={{fontSize:12,color:"var(--muted)",marginBottom:6}}>Edit tags (comma-separated) · {draftCount} tag{draftCount !== 1 ? "s" : ""}</div>
            {/* Fixed size: wraps inside the box and scrolls, never grows past the page. */}
            <textarea className="textarea" rows={3} value={tagInput} onChange={e => setTagInput(e.target.value)}
              style={{height:84,maxWidth:"100%",resize:"none",overflowY:"auto",overflowWrap:"anywhere",lineHeight:1.5}} />
            {clearTagsConfirm && <ConfirmModal message="Clear manual tag override?" onConfirm={clearTags} onCancel={() => setClearTagsConfirm(false)} confirmLabel="Clear" confirmClass="btn-secondary" />}
            <div style={{display:"flex",gap:8,marginTop:8}}>
              <button className="btn btn-primary btn-sm" onClick={saveTags} disabled={saving}>Save Tags</button>
              <button className="btn btn-secondary btn-sm" onClick={() => setClearTagsConfirm(true)}>Clear Override</button>
            </div>
            {/* Tag suggestion */}
            {hasPerm(permissions, "tags.manage") && (
              <SuggestTagInline path={encoded} onToast={onToast} />
            )}
          </div>
          );
        })()}

        {/* Tab: Audio */}
        {tab === "audio" && (() => {
          // Backend statuses (telesaved/audio.py): status not_analyzed | complete | failed | missing_file,
          // transcript_status not_requested | complete | no_audio | failed | unavailable.
          const audio = audioStatus || {};
          const status = audio.status || "not_analyzed";
          const tstatus = audio.transcript_status || "not_requested";
          const canRun = hasPerm(permissions, "content.manage");
          const hasTranscript = (audio.transcript_segments || []).length > 0 || !!(audio.transcript_script || audio.transcript_text);
          const createBtn = label => canRun
            ? <button className="btn btn-primary btn-sm" onClick={() => triggerAudio(true)} disabled={analyzeLoading}>{label}</button>
            : <div style={{fontSize:12,color:"var(--muted)"}}>Ask someone with content-manage permission to create one.</div>;
          return (
          <div style={{marginTop:16}}>
            {status === "complete" && audio.has_audio && (
              <div style={{display:"flex",gap:16,fontSize:12,color:"var(--muted)",marginBottom:12,flexWrap:"wrap"}}>
                {audio.codec && <span>🎵 {audio.codec}{audio.channels ? ` · ${audio.channels} ch` : ""}{audio.sample_rate ? ` · ${Math.round(audio.sample_rate/1000)} kHz` : ""}</span>}
                {audio.active_audio_percent != null && <span>🔊 {Math.round(audio.active_audio_percent)}% non-silent</span>}
                {audio.transcript_engine && <span>🤖 {audio.transcript_engine}</span>}
              </div>
            )}
            {analyzeLoading ? (
              <div style={{color:"var(--warning)"}}>
                ⏳ Transcribing with Whisper… Long videos can take several minutes. You can leave this page; the job keeps running on the Jobs page.
              </div>
            ) : status === "missing_file" ? (
              <div style={{color:"var(--danger)"}}>The video file is missing, so there is no audio to transcribe.</div>
            ) : status === "failed" ? (
              <div>
                <div style={{color:"var(--danger)",marginBottom:12}}>Audio analysis failed: {audio.error || "Unknown error"}</div>
                {createBtn("Retry")}
              </div>
            ) : status === "complete" && tstatus === "no_audio" ? (
              <div style={{color:"var(--muted)"}}>This video has no audio track.</div>
            ) : hasTranscript ? (
              <>
                {(audio.transcript_quality_warnings || []).length > 0 && (
                  <div style={{fontSize:12,color:"var(--warning)",marginBottom:10}}>⚠ {audio.transcript_quality_warnings.join(" ")}</div>
                )}
                <TranscriptView
                  audioStatus={audio}
                  item={item}
                  encoded={encoded}
                  analyzeLoading={analyzeLoading}
                  canRun={canRun}
                  onReanalyze={() => triggerAudio(true)}
                  onToast={onToast}
                />
              </>
            ) : tstatus === "failed" || tstatus === "unavailable" ? (
              <div>
                <div style={{color:"var(--danger)",marginBottom:12}}>
                  {tstatus === "unavailable" ? "Whisper isn't available on this server" : "Transcription failed"}{audio.transcript_error ? `: ${audio.transcript_error}` : "."}
                </div>
                {createBtn("Try again")}
              </div>
            ) : (
              <div>
                <div style={{color:"var(--muted)",marginBottom:12}}>
                  {tstatus === "complete" ? "Whisper ran but heard no speech." : "No transcript yet."}
                </div>
                {createBtn(tstatus === "complete" ? "Transcribe again" : "🎙 Create transcript")}
              </div>
            )}
          </div>
          );
        })()}

        {/* Tab: Scenes */}
        {tab === "scenes" && (() => {
          // scene_timeline is {scene_count, scenes: [{index, time, time_human, duration_human, title, thumbnail_url}]};
          // frame_urls is [{url, label}]. Both were read as plain arrays/strings before, so every image broke.
          const scenes = (item.scene_timeline && item.scene_timeline.scenes) || [];
          const frames = (item.frame_urls || []).map(f => typeof f === "string" ? { url: f } : f).filter(f => f && f.url);
          const canRun = hasPerm(permissions, "content.manage");
          const hideBroken = e => { e.currentTarget.style.visibility = "hidden"; };
          return (
          <div style={{marginTop:16}}>
            <div style={{display:"flex",alignItems:"center",gap:10,marginBottom:10,flexWrap:"wrap"}}>
              <div style={{fontSize:12,color:"var(--muted)"}}>
                {scenes.length > 0 ? `${scenes.length} scene${scenes.length !== 1 ? "s" : ""} · click one to play from there` : "No scenes detected yet."}
              </div>
              {canRun && (
                <button className="btn btn-secondary btn-sm" onClick={detectScenes} disabled={scenesBusy || !item.exists}>
                  {scenesBusy ? "Detecting…" : scenes.length > 0 ? "🔄 Re-detect scenes" : "🎬 Detect scenes"}
                </button>
              )}
            </div>
            {scenes.length > 0 && (
              <div style={{display:"grid",gridTemplateColumns:"repeat(auto-fill,minmax(160px,1fr))",gap:12,marginBottom:20}}>
                {scenes.map((scene, i) => (
                  <a key={scene.index || i} href={`${item.playback_url || item.file_url}#t=${Math.max(0, Number(scene.time) || 0)}`} target="_blank" rel="noreferrer"
                     style={{display:"block",borderRadius:"var(--radius)",overflow:"hidden",background:"var(--panel-2)",color:"inherit",textDecoration:"none"}}>
                    <img src={scene.thumbnail_url || item.thumb_url} alt={scene.title || `Scene ${i+1}`} loading="lazy" onError={hideBroken}
                         style={{width:"100%",aspectRatio:"16/9",objectFit:"cover",display:"block",background:"#0a0e14"}} />
                    <div style={{padding:"6px 8px",fontSize:12,display:"flex",justifyContent:"space-between",gap:6}}>
                      <span style={{overflow:"hidden",textOverflow:"ellipsis",whiteSpace:"nowrap"}}>{scene.title || `Scene ${i+1}`}</span>
                      <span style={{color:"var(--muted)",flexShrink:0}}>{scene.time_human || fmt(scene.time)}{scene.duration_human && scene.duration_human !== "—" ? ` · ${scene.duration_human}` : ""}</span>
                    </div>
                  </a>
                ))}
              </div>
            )}
            {frames.length > 0 && (
              <div>
                <div style={{fontSize:12,color:"var(--muted)",marginBottom:8}}>Frame samples</div>
                <div className="frames-strip">
                  {frames.map((f, i) => (
                    <div key={f.url} style={{textAlign:"center",flexShrink:0}}>
                      <img src={f.url} alt={`Frame ${i+1}`} className="frame-thumb" loading="lazy" onError={hideBroken} />
                      {f.label && <div style={{fontSize:11,color:"var(--muted)",marginTop:3}}>{f.label}</div>}
                    </div>
                  ))}
                </div>
              </div>
            )}
            {scenes.length === 0 && frames.length === 0 && !canRun && (
              <div style={{color:"var(--muted)"}}>Ask someone with content-manage permission to detect scenes.</div>
            )}
          </div>
          );
        })()}

        {/* Tab: Similar */}
        {tab === "similar" && (
          <div style={{marginTop:16}}>
            {item.similar && item.similar.length > 0 ? (
              <div style={{display:"grid",gridTemplateColumns:"repeat(auto-fill,minmax(180px,1fr))",gap:12}}>
                {item.similar.map(s => (
                  <div key={s.path} style={{cursor:"pointer",borderRadius:"var(--radius)",overflow:"hidden",background:"var(--panel-2)"}} onClick={() => window.history.pushState && (window.location.hash = "#/item/" + encodeURIComponent(s.path))}>
                    <img src={s.thumb_url} alt={s.filename} style={{width:"100%",aspectRatio:"16/9",objectFit:"cover",display:"block"}} />
                    <div style={{padding:"6px 8px",fontSize:12,color:"var(--muted)",overflow:"hidden",textOverflow:"ellipsis",whiteSpace:"nowrap"}}>{s.filename}</div>
                    {s.similarity != null && <div style={{padding:"0 8px 6px",fontSize:11,color:"var(--accent)"}}>{(s.similarity*100).toFixed(0)}% match</div>}
                  </div>
                ))}
              </div>
            ) : (
              <div style={{color:"var(--muted)"}}>No similar videos found. Reprocess to build embeddings.</div>
            )}
          </div>
        )}

        {/* Tab: Info */}
        {tab === "info" && (
          <div style={{marginTop:16}}>
            <table style={{width:"100%",fontSize:13,borderCollapse:"collapse"}}>
              <tbody>
                {[
                  ["Filename", item.filename],
                  ["Path", item.path],
                  ["Source", item.source || "—"],
                  ["Size", item.size_human],
                  ["Duration", fmt(item.duration)],
                  ["Resolution", item.resolution || "—"],
                  ["Date added", item.date || "—"],
                  ["Language", item.audio_language || "—"],
                  ["Score", item.final_score != null ? item.final_score.toFixed(3) : "—"],
                  ["Hash (SHA256)", item.sha256 ? item.sha256.slice(0,16)+"…" : "—"],
                  ["File exists", item.exists ? "✓ Yes" : "✗ Missing"],
                ].map(([k, v]) => (
                  <tr key={k} style={{borderBottom:"1px solid var(--border)"}}>
                    <td style={{padding:"7px 0",color:"var(--muted)",width:140,verticalAlign:"top"}}>{k}</td>
                    <td style={{padding:"7px 0",wordBreak:"break-all"}}>{v}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div style={{marginTop:20}}>
              <div style={{fontWeight:600,marginBottom:10}}>Personal</div>
              <label className="field-label">Rating (1–5)</label>
              <input className="field" type="number" min={0} max={5} value={personalForm.rating} onChange={e => setPersonalForm(f => ({...f, rating: parseInt(e.target.value)||0}))} style={{width:80}} />
              <label className="field-label" style={{marginTop:8}}>Notes</label>
              <textarea className="textarea" rows={3} value={personalForm.notes} onChange={e => setPersonalForm(f => ({...f, notes: e.target.value}))} style={{height:84,resize:"none",overflowY:"auto",overflowWrap:"anywhere"}} />
              <div style={{display:"flex",alignItems:"center",gap:8,marginTop:8}}>
                <input type="checkbox" id="fav" checked={personalForm.favorite} onChange={e => setPersonalForm(f => ({...f, favorite: e.target.checked}))} style={{accentColor:"var(--accent)"}} />
                <label htmlFor="fav">Favorite</label>
              </div>
              <button className="btn btn-primary btn-sm" style={{marginTop:10}} onClick={savePersonal}>Save Personal</button>
            </div>
          </div>
        )}
      </div>
    );
  }


  /* ─────────── TranscriptView ─────────── */
  function TranscriptView({ audioStatus, item, encoded, analyzeLoading, canRun, onReanalyze, onToast }) {
    // Only transcript_segments: audio.segments are silence-detection ranges, not speech.
    const segments = audioStatus.transcript_segments || [];
    const hasSegments = segments.length > 0;
    const speakerMode = audioStatus.transcript_speaker_mode || "";
    const [editIdx, setEditIdx] = useState(null);
    const [editVal, setEditVal] = useState("");
    const [localSegs, setLocalSegs] = useState(null); // overrides if user edits
    const [saving, setSaving] = useState(false);
    const [viewMode, setViewMode] = useState("segments"); // "segments" | "plain"

    const displaySegs = localSegs || segments;

    // Colour-cycle per unique speaker name
    const speakerColorMap = {};
    const palette = ["speaker-1","speaker-2","speaker-3","speaker-4"];
    let colorIdx = 0;
    displaySegs.forEach(seg => {
      const sp = seg.speaker || "Speaker 1";
      if (!speakerColorMap[sp]) speakerColorMap[sp] = palette[colorIdx++ % palette.length];
    });

    function startEdit(i, text) { setEditIdx(i); setEditVal(text); }
    function cancelEdit() { setEditIdx(null); setEditVal(""); }
    function commitEdit(i) {
      const updated = displaySegs.map((seg, idx) => idx === i ? {...seg, text: editVal} : seg);
      setLocalSegs(updated);
      setEditIdx(null);
    }

    async function saveEdits() {
      if (!localSegs) return;
      setSaving(true);
      try {
        await api(`/api/item/${encoded}/audio/transcript`, {
          method: "POST",
          body: JSON.stringify({ segments: localSegs }),
        });
        onToast("Transcript saved");
        setLocalSegs(null); // edits are now persisted — clear local override
      } catch (e) {
        onToast(e.message || "Failed to save transcript", "error");
      }
      setSaving(false);
    }

    const plainText = audioStatus.transcript_script || audioStatus.transcript_text || audioStatus.transcript || "";

    return (
      <div>
        {/* Action bar */}
        <div style={{display:"flex",gap:8,marginBottom:12,flexWrap:"wrap",alignItems:"center"}}>
          <a className="btn btn-secondary btn-sm" href={`/api/item/${encoded}/transcript.srt`} download>⬇ SRT</a>
          <a className="btn btn-secondary btn-sm" href={`/api/item/${encoded}/transcript.vtt`} download>⬇ VTT</a>
          {canRun && <button className="btn btn-secondary btn-sm" onClick={onReanalyze} disabled={analyzeLoading}>🔄 Re-transcribe</button>}
          {hasSegments && (
            <>
              <button className="btn btn-secondary btn-sm" onClick={() => setViewMode(v => v === "segments" ? "plain" : "segments")}>
                {viewMode === "segments" ? "Plain text" : "Segmented"}
              </button>
              {localSegs && <button className="btn btn-primary btn-sm" onClick={saveEdits} disabled={saving}>💾 Save edits</button>}
              {localSegs && <button className="btn btn-secondary btn-sm" onClick={() => setLocalSegs(null)}>Discard</button>}
            </>
          )}
        </div>

        {/* Metadata row */}
        <div style={{display:"flex",gap:16,fontSize:12,color:"var(--muted)",marginBottom:12,flexWrap:"wrap"}}>
          {item.audio_language && <span>🗣 Language: <strong style={{color:"var(--text)"}}>{item.audio_language}</strong></span>}
          {audioStatus.duration_human && <span>⏱ {audioStatus.duration_human}</span>}
          {hasSegments && <span>📝 {displaySegs.length} segment{displaySegs.length !== 1 ? "s" : ""}</span>}
          {speakerMode === "heuristic" && <span title="Speaker labels are estimated by turn-taking heuristic, not true diarization">👤 Heuristic speakers</span>}
          {speakerMode === "native" && <span>👤 Native speaker labels</span>}
        </div>

        {/* Segmented view */}
        {hasSegments && viewMode === "segments" && (
          <div style={{maxHeight:420,overflowY:"auto",background:"var(--panel-2)",borderRadius:"var(--radius)",padding:"8px 12px"}}>
            {displaySegs.map((seg, i) => (
              <div key={i} className="transcript-seg">
                <span className="transcript-ts">{seg.timestamp || seg.start_human || ""}</span>
                <span className="transcript-speaker">
                  <span className={`speaker-badge ${speakerColorMap[seg.speaker || "Speaker 1"] || "speaker-1"}`}>
                    {(seg.speaker || "S1").replace("Speaker ","S")}
                  </span>
                </span>
                <div className="transcript-text" style={{flex:1}}>
                  {editIdx === i ? (
                    <textarea
                      className="transcript-text editing"
                      value={editVal}
                      onChange={e => setEditVal(e.target.value)}
                      onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); commitEdit(i); } if (e.key === "Escape") cancelEdit(); }}
                      rows={Math.max(1, Math.ceil(editVal.length / 60))}
                      autoFocus
                    />
                  ) : (
                    <span
                      style={{cursor:"text"}}
                      title="Click to edit"
                      onDoubleClick={() => startEdit(i, seg.text)}
                    >{seg.text}</span>
                  )}
                </div>
                {editIdx === i && (
                  <div style={{display:"flex",flexDirection:"column",gap:3,marginLeft:6}}>
                    <button className="btn btn-primary btn-sm" style={{padding:"2px 8px",fontSize:11}} onClick={() => commitEdit(i)}>✓</button>
                    <button className="btn btn-secondary btn-sm" style={{padding:"2px 8px",fontSize:11}} onClick={cancelEdit}>✕</button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}

        {/* Plain text fallback / toggle */}
        {(!hasSegments || viewMode === "plain") && plainText && (
          <div style={{background:"var(--panel-2)",borderRadius:"var(--radius)",padding:12,maxHeight:360,overflowY:"auto",fontSize:12,lineHeight:1.8,whiteSpace:"pre-wrap",color:"var(--muted)"}}>
            {plainText}
          </div>
        )}

        {!hasSegments && !plainText && (
          <div style={{color:"var(--muted)",fontSize:13}}>Transcript is empty.</div>
        )}

        {hasSegments && <div style={{fontSize:11,color:"var(--muted)",marginTop:6}}>Double-click any segment to edit text.</div>}
      </div>
    );
  }


  /* ─────────── SuggestTagInline ─────────── */
  function SuggestTagInline({ path, onToast }) {
    const [open, setOpen] = useState(false);
    const [val, setVal] = useState("");
    const [sending, setSending] = useState(false);
    async function submit() {
      if (!val.trim()) return;
      setSending(true);
      try {
        await api("/api/tags/suggest", { method: "POST", body: JSON.stringify({ tag: val.trim(), video_path: decodeURIComponent(path) }) });
        onToast("Suggestion submitted");
        setVal(""); setOpen(false);
      } catch (e) { onToast(e.message, "error"); }
      setSending(false);
    }
    return (
      <div style={{marginTop:16}}>
        {!open ? (
          <button className="btn btn-secondary btn-sm" onClick={() => setOpen(true)}>+ Suggest Tag</button>
        ) : (
          <div style={{display:"flex",gap:8,alignItems:"center"}}>
            <input className="field" style={{flex:1}} type="text" value={val} onChange={e => setVal(e.target.value)} placeholder="New tag name…" onKeyDown={e => e.key === "Enter" && submit()} autoFocus />
            <button className="btn btn-primary btn-sm" onClick={submit} disabled={sending}>Submit</button>
            <button className="btn btn-secondary btn-sm" onClick={() => setOpen(false)}>Cancel</button>
          </div>
        )}
      </div>
    );
  }


  /* ─────────── AILibrarian ─────────── */
  function AILibrarian({ onOpen, onClose }) {
    const [messages, setMessages] = useState([]);   // [{role:"user"|"assistant", text, items, reasons}]
    const [input, setInput] = useState("");
    const [loading, setLoading] = useState(false);
    const [suggestions, setSuggestions] = useState([]);
    const bodyRef = useRef(null);

    useEffect(() => {
      api("/api/librarian/suggestions")
        .then(r => setSuggestions(r.suggestions || []))
        .catch(() => {});
    }, []);

    useEffect(() => {
      if (bodyRef.current) bodyRef.current.scrollTop = bodyRef.current.scrollHeight;
    }, [messages]);

    async function ask(prompt) {
      const q = (prompt || input).trim();
      if (!q) return;
      setInput("");
      setMessages(m => [...m, { role: "user", text: q }]);
      setLoading(true);
      try {
        const r = await api("/api/librarian/ask", {
          method: "POST",
          body: JSON.stringify({ prompt: q }),
        });
        if (r && r.ok) {
          setMessages(m => [...m, {
            role: "assistant",
            text: r.answer,
            items: r.items || [],
            reasons: r.reasons || {},
            total: r.total_items,
          }]);
        } else {
          setMessages(m => [...m, { role: "assistant", text: r?.error || "Something went wrong." }]);
        }
      } catch (e) {
        setMessages(m => [...m, { role: "assistant", text: e.message }]);
      }
      setLoading(false);
    }

    function reasonChips(reasons) {
      if (!reasons || typeof reasons !== "object") return null;
      const chips = Object.entries(reasons).filter(([,v]) => v).map(([k,v]) =>
        `${k}: ${Array.isArray(v) ? v.join(", ") : v}`
      );
      if (!chips.length) return null;
      return (
        <div className="librarian-reasons">
          {chips.map((c,i) => <span key={i} className="librarian-chip">{c}</span>)}
        </div>
      );
    }

    return (
      <>
        <div className="librarian-overlay-bg" onClick={onClose} />
        <div className="librarian-panel">
          <div className="librarian-header">
            <div style={{fontWeight:700,fontSize:15}}>✨ AI Librarian</div>
            <button className="btn btn-secondary btn-sm" onClick={onClose}>✕ Close</button>
          </div>

          <div className="librarian-body" ref={bodyRef}>
            {/* Empty state — show suggestions */}
            {messages.length === 0 && (
              <div>
                <div style={{color:"var(--muted)",fontSize:13,marginBottom:12}}>
                  Ask me anything about your library in plain English.
                </div>
                {suggestions.map((s, i) => (
                  <div key={i} className="librarian-suggestion" onClick={() => ask(s)}>{s}</div>
                ))}
              </div>
            )}

            {/* Conversation */}
            {messages.map((msg, i) => (
              <div key={i}>
                <div className={`librarian-bubble ${msg.role}`}>
                  {msg.text}
                  {msg.role === "assistant" && msg.total != null && (
                    <div style={{fontSize:11,color:"var(--muted)",marginTop:4}}>
                      {msg.total} result{msg.total !== 1 ? "s" : ""}
                      {msg.items && msg.items.length < msg.total ? ` (showing ${msg.items.length})` : ""}
                    </div>
                  )}
                  {msg.role === "assistant" && reasonChips(msg.reasons)}
                </div>
                {msg.items && msg.items.length > 0 && (
                  <div className="librarian-results">
                    {msg.items.slice(0,12).map(item => (
                      <div key={item.path} className="librarian-result-row" onClick={() => { onOpen(item.path); onClose(); }}>
                        <img className="librarian-result-thumb" src={item.thumb_url} alt={item.filename}
                          onError={e => e.target.style.display="none"} />
                        <div style={{flex:1,minWidth:0}}>
                          <div style={{overflow:"hidden",textOverflow:"ellipsis",whiteSpace:"nowrap",fontSize:12,fontWeight:500}}>{item.filename}</div>
                          <div style={{fontSize:11,color:"var(--muted)"}}>{item.size_human} · {item.duration ? fmt(item.duration) : "—"}</div>
                        </div>
                      </div>
                    ))}
                    {msg.items.length > 12 && (
                      <div style={{fontSize:11,color:"var(--muted)",textAlign:"center",padding:"4px 0"}}>+{msg.items.length-12} more</div>
                    )}
                  </div>
                )}
              </div>
            ))}

            {loading && (
              <div className="librarian-bubble assistant" style={{color:"var(--muted)"}}>
                <span className="wizard-spinner" /> Thinking…
              </div>
            )}
          </div>

          <div className="librarian-input-row">
            <input className="field" style={{flex:1}} type="text" value={input}
              onChange={e => setInput(e.target.value)}
              onKeyDown={e => e.key === "Enter" && !loading && ask()}
              placeholder="Show me long videos tagged Oral…"
              autoFocus />
            <button className="btn btn-primary btn-sm" onClick={() => ask()} disabled={loading || !input.trim()}>Ask</button>
          </div>
        </div>
      </>
    );
  }


  /* ─────────── LibraryPage ─────────── */
  function LibraryPage({ onOpen, onToast }) {
    const [items, setItems] = useState([]);
    const [total, setTotal] = useState(0);
    const [page, setPage] = useState(1);
    const [totalPages, setTotalPages] = useState(1);
    const [loading, setLoading] = useState(false);
    const [viewMode, setViewMode] = useState("grid");
    const [showLibrarian, setShowLibrarian] = useState(false);
    const [selected, setSelected] = useState(new Set());
    const [q, setQ] = useState("");
    const [qDraft, setQDraft] = useState("");
    const [sortBy, setSortBy] = useState("date");
    const [sortDir, setSortDir] = useState("desc");
    const [showFilters, setShowFilters] = useState(false);
    const [filters, setFilters] = useState({ tag: "", source: "", min: "", audio_language: "", scene_composition: "", performer_presentation: "", act_tag: "", duration_min: "", duration_max: "" });
    const [sources, setSources] = useState([]);
    const [deleteTarget, setDeleteTarget] = useState(null);
    const [bulkDeleteConfirm, setBulkDeleteConfirm] = useState(false);

    const setF = (k, v) => setFilters(f => ({...f, [k]: v}));

    async function loadSources() {
      try { const r = await api("/api/sources"); setSources(r.sources || []); } catch {}
    }
    useEffect(() => { loadSources(); }, []);

    async function load(pg = page) {
      setLoading(true);
      try {
        const params = new URLSearchParams({ page: pg, sort: sortBy, dir: sortDir });
        if (q) params.set("q", q);
        if (filters.tag) params.set("tag", filters.tag);
        if (filters.source) params.set("source", filters.source);
        if (filters.min) params.set("min", filters.min);
        if (filters.audio_language) params.set("audio_language", filters.audio_language);
        if (filters.scene_composition) params.set("scene_composition", filters.scene_composition);
        if (filters.performer_presentation) params.set("performer_presentation", filters.performer_presentation);
        if (filters.act_tag) params.set("act_tag", filters.act_tag);
        if (filters.duration_min) params.set("duration_min", filters.duration_min);
        if (filters.duration_max) params.set("duration_max", filters.duration_max);
        const r = await api(`/api/library?${params}`);
        setItems(r.items || []);
        setTotal(r.total_items ?? r.total ?? 0);
        setTotalPages(r.total_pages || 1);
        setSelected(new Set());
      } catch (e) { onToast(e.message, "error"); }
      setLoading(false);
    }

    useEffect(() => { load(page); }, [page, sortBy, sortDir, q]);

    function handleSearch(e) { e.preventDefault(); setPage(1); setQ(qDraft); }

    function toggleSelect(path) {
      setSelected(s => { const n = new Set(s); n.has(path) ? n.delete(path) : n.add(path); return n; });
    }
    function selectAll() { setSelected(new Set(items.map(i => i.path))); }
    function clearSelect() { setSelected(new Set()); }

    async function bulkDelete() {
      setBulkDeleteConfirm(false);
      try {
        await api("/api/delete-bulk", { method: "POST", body: JSON.stringify({ paths: [...selected] }) });
        onToast(`Deleted ${selected.size} item(s)`);
        load(page);
      } catch (e) { onToast(e.message, "error"); }
    }

    async function doDelete(path) {
      try {
        await api(`/api/item/${encodeURIComponent(path)}`, { method: "DELETE" });
        onToast("Moved to trash");
        setDeleteTarget(null);
        load(page);
      } catch (e) { onToast(e.message, "error"); setDeleteTarget(null); }
    }

    const sortProps = { sortBy, setSortBy, sortDir, setSortDir };

    return (
      <div style={{padding:24}}>
        {deleteTarget && <ConfirmModal message={`Move "${deleteTarget}" to trash?`} onConfirm={() => doDelete(deleteTarget)} onCancel={() => setDeleteTarget(null)} />}
        {bulkDeleteConfirm && <ConfirmModal message={`Move ${selected.size} item(s) to trash?`} onConfirm={bulkDelete} onCancel={() => setBulkDeleteConfirm(false)} />}

        {/* AI Librarian slide-in */}
        {showLibrarian && <AILibrarian onOpen={onOpen} onClose={() => setShowLibrarian(false)} />}

        {/* Topbar */}
        <div className="topbar">
          <form onSubmit={handleSearch} style={{flex:1,display:"flex",gap:8}}>
            <input className="topbar-search" type="text" value={qDraft} onChange={e => setQDraft(e.target.value)} placeholder="Search videos… (name, tag, #source)" />
            <button className="btn btn-primary btn-sm" type="submit">Search</button>
          </form>
          <button className="btn btn-secondary btn-sm" onClick={() => setShowFilters(f => !f)}>⚙ Filters</button>
          <button className="btn btn-secondary btn-sm" title="AI Librarian" onClick={() => setShowLibrarian(l => !l)} style={{color:"var(--accent)"}}>✨ Ask AI</button>
          <button className="btn btn-secondary btn-sm" title="Grid view" onClick={() => setViewMode("grid")} style={{opacity: viewMode==="grid"?1:0.5}}>⊞</button>
          <button className="btn btn-secondary btn-sm" title="List view" onClick={() => setViewMode("list")} style={{opacity: viewMode==="list"?1:0.5}}>≡</button>
        </div>

        {/* Filters panel */}
        {showFilters && (
          <div style={{background:"var(--panel-2)",borderRadius:"var(--radius)",padding:16,marginBottom:16,display:"grid",gridTemplateColumns:"repeat(auto-fill,minmax(180px,1fr))",gap:10}}>
            <div>
              <div className="field-label">Source</div>
              <select className="field" value={filters.source} onChange={e => setF("source", e.target.value)}>
                <option value="">All sources</option>
                {sources.map(s => <option key={s.id || s.name} value={s.name}>{s.name}</option>)}
              </select>
            </div>
            <div>
              <div className="field-label">Tag</div>
              <input className="field" type="text" value={filters.tag} onChange={e => setF("tag", e.target.value)} placeholder="any tag" />
            </div>
            <div>
              <div className="field-label">Act Tag</div>
              <input className="field" type="text" value={filters.act_tag} onChange={e => setF("act_tag", e.target.value)} placeholder="Oral, Anal…" />
            </div>
            <div>
              <div className="field-label">Language</div>
              <input className="field" type="text" value={filters.audio_language} onChange={e => setF("audio_language", e.target.value)} placeholder="en, es…" />
            </div>
            <div>
              <div className="field-label">Scene Composition</div>
              <input className="field" type="text" value={filters.scene_composition} onChange={e => setF("scene_composition", e.target.value)} placeholder="duo_mm…" />
            </div>
            <div>
              <div className="field-label">Performers</div>
              <input className="field" type="text" value={filters.performer_presentation} onChange={e => setF("performer_presentation", e.target.value)} placeholder="female, male…" />
            </div>
            <div>
              <div className="field-label">Min score</div>
              <input className="field" type="number" step="0.01" min={0} max={1} value={filters.min} onChange={e => setF("min", e.target.value)} placeholder="0.5" />
            </div>
            <div>
              <div className="field-label">Duration (s) min</div>
              <input className="field" type="number" value={filters.duration_min} onChange={e => setF("duration_min", e.target.value)} placeholder="60" />
            </div>
            <div>
              <div className="field-label">Duration (s) max</div>
              <input className="field" type="number" value={filters.duration_max} onChange={e => setF("duration_max", e.target.value)} placeholder="3600" />
            </div>
            <div style={{alignSelf:"flex-end"}}>
              <button className="btn btn-primary btn-sm" style={{width:"100%"}} onClick={() => { setPage(1); load(1); }}>Apply</button>
            </div>
          </div>
        )}

        {/* Bulk actions */}
        {selected.size > 0 && (
          <div style={{display:"flex",gap:8,alignItems:"center",marginBottom:12,background:"var(--panel-2)",padding:"8px 12px",borderRadius:"var(--radius)"}}>
            <span style={{color:"var(--muted)",fontSize:13}}>{selected.size} selected</span>
            <button className="btn btn-danger btn-sm" onClick={() => { if (selected.size) setBulkDeleteConfirm(true); }}>🗑 Delete selected</button>
            <button className="btn btn-secondary btn-sm" onClick={clearSelect}>Clear</button>
            <button className="btn btn-secondary btn-sm" onClick={selectAll}>Select all on page</button>
          </div>
        )}

        {/* Summary */}
        <div style={{color:"var(--muted)",fontSize:12,marginBottom:12}}>{loading ? "Loading…" : `${total} videos`}</div>

        {/* Loading skeleton */}
        {loading && (
          <div className="video-grid" aria-busy="true" aria-label="Loading library…">
            {Array.from({length: 12}).map((_, i) => (
              <div key={i} style={{borderRadius:"var(--radius-lg)",background:"var(--panel)",overflow:"hidden",animation:"pulse 1.4s ease-in-out infinite",animationDelay:`${i*0.07}s`}}>
                <div style={{width:"100%",paddingBottom:"56.25%",background:"var(--panel-2)"}} />
                <div style={{padding:"10px 12px 12px"}}>
                  <div style={{height:12,borderRadius:4,background:"var(--panel-2)",marginBottom:8,width:"80%"}} />
                  <div style={{height:10,borderRadius:4,background:"var(--panel-2)",width:"50%"}} />
                </div>
              </div>
            ))}
          </div>
        )}

        {/* Empty state */}
        {!loading && items.length === 0 && (
          <div className="empty">
            <div className="empty-icon">🎬</div>
            <div className="empty-title">No videos found</div>
            <div style={{color:"var(--muted)",fontSize:13}}>Try adjusting your search or filters, or add a Telegram source in Administration → Sources.</div>
          </div>
        )}

        {/* Grid view */}
        {!loading && viewMode === "grid" && items.length > 0 && (
          <div className="video-grid">
            {items.map(item => (
              <VideoCard key={item.path} item={item} onOpen={onOpen}
                selected={selected.has(item.path)} onSelect={toggleSelect}
                onDelete={p => setDeleteTarget(p)} />
            ))}
          </div>
        )}

        {/* List view */}
        {!loading && viewMode === "list" && items.length > 0 && (
          <div style={{overflowX:"auto"}}>
            <table className="lib-table">
              <thead>
                <tr>
                  <th style={{width:32}}></th>
                  <SortTh col="filename" label="File" {...sortProps} />
                  <SortTh col="size" label="Size" {...sortProps} />
                  <SortTh col="duration" label="Duration" {...sortProps} />
                  <SortTh col="date" label="Date" {...sortProps} />
                  <SortTh col="audio_language" label="Lang" {...sortProps} />
                  <th>Tags</th>
                  <SortTh col="score" label="Score" {...sortProps} />
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {items.map(item => (
                  <ListRow key={item.path} item={item} onOpen={onOpen}
                    selected={selected.has(item.path)} onSelect={toggleSelect}
                    onDelete={p => setDeleteTarget(p)} />
                ))}
              </tbody>
            </table>
          </div>
        )}

        <Pagination page={page} totalPages={totalPages} onChange={p => setPage(p)} />
      </div>
    );
  }

  /* ─────────── WatchLaterPage ─────────── */
  function WatchLaterPage({ onOpen, onToast }) {
    const [items, setItems] = useState([]);
    const [loading, setLoading] = useState(true);
    async function load() {
      setLoading(true);
      try { const r = await api("/api/watch"); setItems(Array.isArray(r.watch_later) ? r.watch_later : []); }
      catch (e) { onToast(e.message, "error"); }
      setLoading(false);
    }
    useEffect(() => { load(); }, []);
    return (
      <div style={{padding:24}}>
        <div style={{fontWeight:700,fontSize:18,marginBottom:16}}>🕐 Watch Later</div>
        {loading && (
          <div className="video-grid" aria-busy="true" aria-label="Loading…">
            {Array.from({length: 8}).map((_, i) => (
              <div key={i} style={{borderRadius:"var(--radius-lg)",background:"var(--panel)",overflow:"hidden",animation:"pulse 1.4s ease-in-out infinite",animationDelay:`${i*0.07}s`}}>
                <div style={{width:"100%",paddingBottom:"56.25%",background:"var(--panel-2)"}} />
                <div style={{padding:"10px 12px 12px"}}>
                  <div style={{height:12,borderRadius:4,background:"var(--panel-2)",marginBottom:8,width:"80%"}} />
                  <div style={{height:10,borderRadius:4,background:"var(--panel-2)",width:"50%"}} />
                </div>
              </div>
            ))}
          </div>
        )}
        {!loading && items.length === 0 && (
          <div className="empty">
            <div className="empty-icon">🕐</div>
            <div className="empty-title">Nothing saved for later</div>
            <div style={{color:"var(--muted)",fontSize:13}}>Open any video and tap "Watch Later" to save it here.</div>
          </div>
        )}
        {items.length > 0 && (
          <div className="video-grid">
            {items.map(item => <VideoCard key={item.path} item={item} onOpen={onOpen} selected={false} onSelect={() => {}} onDelete={() => {}} />)}
          </div>
        )}
      </div>
    );
  }

  /* ─────────── PersonalPage ─────────── */
  function PersonalPage({ onOpen, onToast }) {
    const [items, setItems] = useState([]);
    const [loading, setLoading] = useState(true);
    async function load() {
      setLoading(true);
      try { const r = await api("/api/personal/library"); setItems(r.items || r || []); }
      catch (e) { onToast(e.message, "error"); }
      setLoading(false);
    }
    useEffect(() => { load(); }, []);
    return (
      <div style={{padding:24}}>
        <div style={{fontWeight:700,fontSize:18,marginBottom:16}}>⭐ Personal Library</div>
        {loading && (
          <div className="video-grid" aria-busy="true" aria-label="Loading…">
            {Array.from({length: 8}).map((_, i) => (
              <div key={i} style={{borderRadius:"var(--radius-lg)",background:"var(--panel)",overflow:"hidden",animation:"pulse 1.4s ease-in-out infinite",animationDelay:`${i*0.07}s`}}>
                <div style={{width:"100%",paddingBottom:"56.25%",background:"var(--panel-2)"}} />
                <div style={{padding:"10px 12px 12px"}}>
                  <div style={{height:12,borderRadius:4,background:"var(--panel-2)",marginBottom:8,width:"80%"}} />
                  <div style={{height:10,borderRadius:4,background:"var(--panel-2)",width:"50%"}} />
                </div>
              </div>
            ))}
          </div>
        )}
        {!loading && items.length === 0 && (
          <div className="empty">
            <div className="empty-icon">⭐</div>
            <div className="empty-title">No personal items yet</div>
            <div style={{color:"var(--muted)",fontSize:13}}>Open any video and add a rating, notes, or mark it as a favorite.</div>
          </div>
        )}
        {items.length > 0 && (
          <div className="video-grid">
            {items.map(item => <VideoCard key={item.path} item={item} onOpen={onOpen} selected={false} onSelect={() => {}} onDelete={() => {}} />)}
          </div>
        )}
      </div>
    );
  }

  /* ─────────── CollectionsPage ─────────── */
  function CollectionsPage({ onToast }) {
    const [collections, setCollections] = useState([]);
    const [loading, setLoading] = useState(true);
    const [creating, setCreating] = useState(false);
    const [newName, setNewName] = useState("");
    const [newQuery, setNewQuery] = useState("");
    const [deleteCollectionId, setDeleteCollectionId] = useState(null);
    async function load() {
      setLoading(true);
      try {
        const r = await api("/api/collections");
        const counts = r.counts || {};
        // Backend stores the search as `q` and returns item counts in a separate map keyed by id.
        setCollections((r.collections || []).map(c => ({ ...c, query: c.q || "", count: counts[c.id] })));
      }
      catch (e) { onToast(e.message, "error"); }
      setLoading(false);
    }
    useEffect(() => { load(); }, []);
    async function create() {
      if (!newName.trim()) return;
      try {
        await api("/api/collections", { method: "POST", body: JSON.stringify({ name: newName.trim(), q: newQuery.trim() }) });
        onToast("Collection created"); setCreating(false); setNewName(""); setNewQuery(""); load();
      } catch (e) { onToast(e.message, "error"); }
    }
    async function del(id) {
      setDeleteCollectionId(null);
      try { await api(`/api/collections/${id}`, { method: "DELETE" }); onToast("Deleted"); load(); }
      catch (e) { onToast(e.message, "error"); }
    }
    return (
      <div style={{padding:24}}>
        {deleteCollectionId && <ConfirmModal message="Delete this collection?" onConfirm={() => del(deleteCollectionId)} onCancel={() => setDeleteCollectionId(null)} />}
        <div style={{display:"flex",alignItems:"center",justifyContent:"space-between",marginBottom:16}}>
          <div style={{fontWeight:700,fontSize:18}}>📂 Collections</div>
          <button className="btn btn-primary btn-sm" onClick={() => setCreating(c => !c)}>+ New Collection</button>
        </div>
        {creating && (
          <div style={{background:"var(--panel-2)",borderRadius:"var(--radius)",padding:16,marginBottom:16}}>
            <label className="field-label">Name</label>
            <input className="field" type="text" value={newName} onChange={e => setNewName(e.target.value)} placeholder="My Collection" />
            <label className="field-label">Smart Query (optional)</label>
            <input className="field" type="text" value={newQuery} onChange={e => setNewQuery(e.target.value)} placeholder="tag:Oral source:MyChannel" />
            <div style={{display:"flex",gap:8,marginTop:10}}>
              <button className="btn btn-primary btn-sm" onClick={create}>Create</button>
              <button className="btn btn-secondary btn-sm" onClick={() => setCreating(false)}>Cancel</button>
            </div>
          </div>
        )}
        {loading && <div style={{color:"var(--muted)"}}>Loading…</div>}
        {!loading && collections.length === 0 && (
          <div className="empty">
            <div className="empty-icon">📂</div>
            <div className="empty-title">No collections yet</div>
            <div style={{color:"var(--muted)",fontSize:13}}>Create a smart collection to automatically group videos by tag, source, or search query.</div>
          </div>
        )}
        {collections.map(c => (
          <div key={c.id} style={{display:"flex",alignItems:"center",gap:12,padding:"10px 0",borderBottom:"1px solid var(--border)"}}>
            <div style={{flex:1}}>
              <div style={{fontWeight:600}}>{c.name}</div>
              {c.query && <div style={{fontSize:12,color:"var(--muted)"}}>{c.query}</div>}
              {c.count != null && <div style={{fontSize:12,color:"var(--muted)"}}>{c.count} items</div>}
            </div>
            <button className="btn btn-danger btn-sm" onClick={() => setDeleteCollectionId(c.id)}>Delete</button>
          </div>
        ))}
      </div>
    );
  }

  /* ─────────── TrashPage ─────────── */
  function TrashPage({ onToast }) {
    const [items, setItems] = useState([]);
    const [loading, setLoading] = useState(true);
    const [emptyTrashConfirm, setEmptyTrashConfirm] = useState(false);
    async function load() {
      setLoading(true);
      try {
        const r = await api("/api/trash");
        // Trash records use trash_id / original_path / trashed_at.
        setItems((r.items || []).map(t => ({ ...t, id: t.trash_id, path: t.original_path, deleted_at: t.trashed_at })));
      }
      catch (e) { onToast(e.message, "error"); }
      setLoading(false);
    }
    useEffect(() => { load(); }, []);
    async function restore(id) {
      try { await api(`/api/trash/${id}/restore`, { method: "POST" }); onToast("Restored"); load(); }
      catch (e) { onToast(e.message, "error"); }
    }
    async function emptyTrash() {
      setEmptyTrashConfirm(false);
      try { await api("/api/trash/empty", { method: "POST" }); onToast("Trash emptied"); load(); }
      catch (e) { onToast(e.message, "error"); }
    }
    return (
      <div style={{padding:24}}>
        {emptyTrashConfirm && <ConfirmModal message="Permanently delete all trashed items? This cannot be undone." onConfirm={emptyTrash} onCancel={() => setEmptyTrashConfirm(false)} />}
        <div style={{display:"flex",alignItems:"center",justifyContent:"space-between",marginBottom:16}}>
          <div style={{fontWeight:700,fontSize:18}}>🗑 Trash</div>
          {items.length > 0 && <button className="btn btn-danger btn-sm" onClick={() => setEmptyTrashConfirm(true)}>Empty Trash</button>}
        </div>
        {loading && <div style={{color:"var(--muted)"}}>Loading…</div>}
        {!loading && items.length === 0 && (
          <div className="empty">
            <div className="empty-icon">🗑</div>
            <div className="empty-title">Trash is empty</div>
          </div>
        )}
        {items.map(item => (
          <div key={item.id || item.path} className="trash-row">
            <img className="trash-thumb" src={item.thumb_url} alt={item.filename} onError={e => e.target.style.display="none"} />
            <div style={{flex:1,minWidth:0}}>
              <div style={{fontWeight:500,overflow:"hidden",textOverflow:"ellipsis",whiteSpace:"nowrap"}}>{item.filename}</div>
              <div style={{fontSize:12,color:"var(--muted)"}}>{item.size_human} · Deleted {item.deleted_at || ""}</div>
            </div>
            <button className="btn btn-secondary btn-sm" onClick={() => restore(item.id || item.path)}>Restore</button>
          </div>
        ))}
      </div>
    );
  }

  /* ─────────── DownloadsPage ─────────── */
  function DownloadsPage({ onToast }) {
    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(true);
    async function load() {
      try {
        const r = await api("/api/downloads");
        // Download records key on message_id and report progress as `percent`.
        const norm = d => ({ ...d, id: d.message_id, name: d.filename || (d.message_id != null ? `Message ${d.message_id}` : ""), progress: d.percent });
        setData({ ...r, active: (r.active || []).map(norm), history: (r.history || []).map(norm) });
      }
      catch (e) { onToast(e.message, "error"); }
      setLoading(false);
    }
    useEffect(() => { load(); }, []);
    useInterval(load, 5000);
    async function pause() { try { await api("/api/downloads/pause", {method:"POST"}); load(); } catch (e) { onToast(e.message,"error"); } }
    async function resume() { try { await api("/api/downloads/resume", {method:"POST"}); load(); } catch (e) { onToast(e.message,"error"); } }
    return (
      <div style={{padding:24}}>
        <div style={{fontWeight:700,fontSize:18,marginBottom:16}}>⬇ Downloads</div>
        {loading && <div style={{color:"var(--muted)"}}>Loading…</div>}
        {data && (
          <>
            {data.storage && (
              <div style={{marginBottom:20}}>
                <div style={{display:"flex",justifyContent:"space-between",fontSize:13,marginBottom:6}}>
                  <span>Storage: {data.storage.used_human} used of {data.storage.total_human}</span>
                  <span style={{color: data.storage.percent_used > 90 ? "var(--danger)" : "var(--muted)"}}>{data.storage.percent_used}%</span>
                </div>
                <div className="progress-track"><div className="progress-fill" style={{width:`${data.storage.percent_used}%`, background: data.storage.percent_used > 90 ? "var(--danger)" : "var(--accent)"}} /></div>
              </div>
            )}
            <div style={{display:"flex",gap:8,marginBottom:16}}>
              <button className="btn btn-secondary btn-sm" onClick={pause}>⏸ Pause All</button>
              <button className="btn btn-secondary btn-sm" onClick={resume}>▶ Resume All</button>
            </div>
            {(data.active || []).length === 0 && (data.history || []).length === 0 && (
              <div className="empty"><div className="empty-icon">⬇</div><div className="empty-title">No downloads</div></div>
            )}
            {(data.active || []).map(d => (
              <div key={d.id || d.name} style={{background:"var(--panel-2)",borderRadius:"var(--radius)",padding:12,marginBottom:8}}>
                <div style={{display:"flex",justifyContent:"space-between",marginBottom:6}}>
                  <span style={{fontWeight:500,overflow:"hidden",textOverflow:"ellipsis"}}>{d.name || d.filename}</span>
                  <span className="pill pill-warning">{d.status || "active"}</span>
                </div>
                {d.progress != null && <div className="progress-track"><div className="progress-fill" style={{width:`${d.progress}%`}} /></div>}
              </div>
            ))}
            {(data.history || []).slice(0,20).map((d, i) => (
              <div key={i} style={{display:"flex",justifyContent:"space-between",padding:"7px 0",borderBottom:"1px solid var(--border)",fontSize:13}}>
                <span style={{color:"var(--muted)",overflow:"hidden",textOverflow:"ellipsis"}}>{d.name || d.filename}</span>
                <span className={`pill ${d.status === "complete" || d.status === "duplicate" ? "pill-green" : "pill-red"}`}>{d.status}</span>
              </div>
            ))}
          </>
        )}
      </div>
    );
  }

  /* ─────────── JobsPage ─────────── */
  function JobsPage({ onToast }) {
    const [jobs, setJobs] = useState([]);
    const [loading, setLoading] = useState(true);
    async function load() {
      try {
        const r = await api("/api/jobs");
        // /api/jobs returns a summary: {active:[...], recent:[...], counts, engine}. Show active first, then recent.
        const s = r.jobs || {};
        const active = s.active || [];
        const seen = new Set(active.map(j => j.id));
        const list = [...active, ...(s.recent || []).filter(j => !seen.has(j.id))];
        setJobs(list.map(j => ({ ...j, name: j.title, type: j.kind, source: j.source_ref, progress: j.percent })));
      }
      catch (e) { onToast(e.message, "error"); }
      setLoading(false);
    }
    useEffect(() => { load(); }, []);
    useInterval(load, 4000);
    async function act(id, action) {
      try { await api(`/api/jobs/${id}/${action}`, { method: "POST" }); load(); }
      catch (e) { onToast(e.message, "error"); }
    }
    const statusColor = s => s === "running" || s === "complete" ? "pill-green" : s === "paused" ? "pill-warning" : s === "failed" || s === "error" ? "pill-red" : "pill-orange";
    return (
      <div style={{padding:24}}>
        <div style={{fontWeight:700,fontSize:18,marginBottom:16}}>⚙ Jobs</div>
        {loading && <div style={{color:"var(--muted)"}}>Loading…</div>}
        {!loading && jobs.length === 0 && (
          <div className="empty"><div className="empty-icon">⚙</div><div className="empty-title">No jobs running</div></div>
        )}
        {jobs.map(job => (
          <div key={job.id} style={{background:"var(--panel-2)",borderRadius:"var(--radius)",padding:12,marginBottom:8}}>
            <div style={{display:"flex",alignItems:"center",gap:10,flexWrap:"wrap"}}>
              <div style={{flex:1,minWidth:0}}>
                <div style={{fontWeight:500,overflow:"hidden",textOverflow:"ellipsis"}}>{job.name || job.type || job.id}</div>
                {job.source && <div style={{fontSize:12,color:"var(--muted)"}}>{job.source}</div>}
                {job.progress != null && (
                  <div style={{display:"flex",alignItems:"center",gap:6,marginTop:6}}>
                    <div className="progress-track" style={{flex:1}}>
                      <div className="progress-fill" style={{width:`${job.progress}%`}} />
                    </div>
                    <span style={{fontSize:11,color:"var(--muted)",whiteSpace:"nowrap"}}>{Math.round(job.progress)}%</span>
                  </div>
                )}
              </div>
              <span className={`pill ${statusColor(job.status)}`}>{job.status}</span>
              <div style={{display:"flex",gap:6}}>
                {job.status === "running" && <button className="btn btn-secondary btn-sm" onClick={() => act(job.id,"pause")}>⏸</button>}
                {job.status === "paused" && <button className="btn btn-secondary btn-sm" onClick={() => act(job.id,"resume")}>▶</button>}
                {(job.status === "running" || job.status === "paused" || job.status === "queued") && (
                  <button className="btn btn-danger btn-sm" onClick={() => act(job.id,"cancel")}>✕</button>
                )}
              </div>
            </div>
          </div>
        ))}
      </div>
    );
  }

  /* ─────────── AdminDashboard ─────────── */
  function AdminDashboard({ onToast }) {
    const [data, setData] = useState(null);
    useEffect(() => {
      api("/api/admin/overview").then(r => {
        // Flatten the overview payload into the card fields this view renders.
        const ls = r.library_stats || {};
        const counts = r.counts || {};
        const jobs = r.jobs || {};
        setData({
          ...r,
          total_videos: ls.total_videos,
          total_size_human: ls.total_size_human,
          source_count: (ls.by_source || []).length,
          jobs_running: (jobs.active || []).length,
          processed_count: counts.indexed_files,
          pending_count: counts.review_queue,
          by_source: (ls.by_source || []).map(s => ({ name: s.label, count: s.count })),
        });
      }).catch(e => onToast(e.message,"error"));
    }, []);
    if (!data) return <div style={{padding:24,color:"var(--muted)"}}>Loading…</div>;
    return (
      <div style={{padding:24}}>
        <div style={{fontWeight:700,fontSize:18,marginBottom:16}}>📊 Dashboard</div>
        <div style={{display:"grid",gridTemplateColumns:"repeat(auto-fill,minmax(160px,1fr))",gap:12,marginBottom:24}}>
          {[
            ["Total Videos", data.total_videos],
            ["Total Size", data.total_size_human],
            ["Sources", data.source_count],
            ["Jobs Running", data.jobs_running],
            ["Indexed", data.processed_count],
            ["Needs Review", data.pending_count],
          ].filter(([,v]) => v != null).map(([k, v]) => (
            <div key={k} style={{background:"var(--panel-2)",borderRadius:"var(--radius)",padding:"14px 16px"}}>
              <div style={{fontSize:22,fontWeight:800,color:"var(--accent)"}}>{v}</div>
              <div style={{fontSize:12,color:"var(--muted)",marginTop:2}}>{k}</div>
            </div>
          ))}
        </div>
        {data.storage && (
          <div style={{marginBottom:24}}>
            <div style={{fontWeight:600,marginBottom:8}}>Storage</div>
            <div style={{display:"flex",justifyContent:"space-between",fontSize:13,marginBottom:6}}>
              <span>{data.storage.used_human} of {data.storage.total_human}</span>
              <span>{data.storage.percent_used}%</span>
            </div>
            <div className="progress-track"><div className="progress-fill" style={{width:`${data.storage.percent_used}%`,background:data.storage.percent_used>90?"var(--danger)":"var(--accent)"}} /></div>
          </div>
        )}
        {data.by_source && data.by_source.length > 0 && (
          <div>
            <div style={{fontWeight:600,marginBottom:8}}>By Source</div>
            {data.by_source.map(s => (
              <div key={s.name} style={{display:"flex",justifyContent:"space-between",padding:"5px 0",borderBottom:"1px solid var(--border)",fontSize:13}}>
                <span>{s.name}</span><span style={{color:"var(--muted)"}}>{s.count} videos</span>
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }

  /* ─────────── AdminSources ─────────── */
  // Admin/Manager groups carry the wildcard "*" instead of each permission, so never test with a bare
  // permissions.includes("x") — that is false for exactly the users who have everything.
  function hasPerm(permissions, perm) {
    const p = permissions || [];
    return p.includes("*") || p.includes(perm);
  }

  // Sources: pick Telegram conversations, set per-source download rules, and backfill history.
  // Every field shown here is enforced by the backend (source_allows_message / process_message /
  // initial_sync). pipeline_mode and media_filter are stored but nothing reads them, so they are not
  // shown; whole profile objects are always resent, so their stored values survive a save.
  const SOURCE_KIND_ICON = { saved: "🔖", channel: "📢", group: "👥", user: "👤", chat: "💬" };
  const DEFAULT_BACKFILL_MESSAGES = "500";

  function sourceRulesSummary(p) {
    const parts = [];
    if (p.enabled === false) parts.push("paused");
    else if (p.download_videos === false) parts.push("not downloading");
    if (p.start_date) parts.push(`since ${p.start_date}`);
    if (p.lookback_days) parts.push(`last ${p.lookback_days} days`);
    if (p.min_size_mb || p.max_size_mb) parts.push(`${p.min_size_mb || 0}–${p.max_size_mb || "∞"} MB`);
    if (p.max_messages_per_run) parts.push(`${p.max_messages_per_run} messages per scan`);
    if (p.destination_subdir) parts.push(`→ ${p.destination_subdir}`);
    if (p.sync_enabled === false) parts.push("no startup scan");
    return parts.join(" · ") || "all history, any size";
  }

  function AdminSources({ onToast, permissions }) {
    const canRun = hasPerm(permissions, "system.admin");   // pipeline + metadata endpoints need it
    // saved = profiles as the server last returned them; draft = the edited copy. POST /api/sources
    // REPLACES the whole list, so save always sends every draft profile; null = not loaded, never POST.
    const [saved, setSaved] = useState(null);
    const [draft, setDraft] = useState(null);
    const [dialogs, setDialogs] = useState([]);
    const [dialogError, setDialogError] = useState("");
    const [pipelines, setPipelines] = useState({});
    const [meta, setMeta] = useState(null);
    const [loading, setLoading] = useState(true);
    const [saving, setSaving] = useState(false);
    const [expanded, setExpanded] = useState(null);
    const [picking, setPicking] = useState(false);
    const [query, setQuery] = useState("");
    const [manual, setManual] = useState("");
    // Per-source Telegram resolve state: automatic attempts are capped per service run.
    const [resolve, setResolve] = useState({});
    const [flood, setFlood] = useState(null);
    const [maxAttempts, setMaxAttempts] = useState(5);
    const [retrying, setRetrying] = useState("");
    const [runCounts, setRunCounts] = useState({});
    const [running, setRunning] = useState("");
    const [metaLimit, setMetaLimit] = useState(DEFAULT_BACKFILL_MESSAGES);

    const dirty = saved !== null && JSON.stringify(saved) !== JSON.stringify(draft);
    const refs = draft ? Object.keys(draft) : [];
    const findRef = ref => refs.find(r => r.toLowerCase() === String(ref).toLowerCase());

    async function loadStatus() {
      if (!canRun) return;
      try {
        const r = await api("/api/admin/source-pipelines");
        setPipelines(Object.fromEntries((r.pipelines || []).map(p => [String(p.ref).toLowerCase(), p])));
      } catch (_) {}
      try { setMeta(await api("/api/admin/telegram-metadata")); } catch (_) {}
    }
    async function load() {
      setLoading(true);
      try {
        const r = await api("/api/sources");
        const profs = r.profiles || {};
        setSaved(profs); setDraft(profs);
        setDialogs(r.dialogs || []);
        setDialogError(r.error || "");
        applyResolve(r);
      } catch (e) { onToast(e.message, "error"); }
      setLoading(false);
      loadStatus();
    }
    useEffect(() => { load(); }, []);

    function applyResolve(r, merge = false) {
      if (!r) return;
      if (r.resolve_status) setResolve(s => merge ? { ...s, ...r.resolve_status } : r.resolve_status);
      if (r.flood_wait) setFlood(r.flood_wait);
      if (r.max_resolve_attempts) setMaxAttempts(r.max_resolve_attempts);
    }
    async function retrySource(ref) {
      setRetrying(ref);
      try {
        const r = await api("/api/sources/retry", { method: "POST", body: JSON.stringify({ ref }) });
        applyResolve(r, true);
        onToast(`Connected to ${r.title || ref}`);
      } catch (e) {
        onToast(e.message, "error");
        try { const r = await api("/api/sources"); applyResolve(r); } catch (_) {}
      }
      setRetrying("");
    }

    function update(ref, patch) { setDraft(d => ({ ...d, [ref]: { ...d[ref], ...patch, ref } })); }
    function addSource(ref, title) {
      ref = String(ref || "").trim();
      if (!ref || !draft) return;
      const existing = findRef(ref);
      if (existing) { setExpanded(existing); onToast("That source is already on the list"); return; }
      // The server fills every other field with its defaults when this is saved.
      setDraft(d => ({ ...d, [ref]: { ref, title: title || ref, enabled: true, sync_enabled: true, download_videos: true, auto_tag: true } }));
      setExpanded(ref);
    }
    function addManual() {
      manual.split(/[\n,]+/).map(x => x.trim()).filter(Boolean).forEach(ref => addSource(ref));
      setManual("");
    }
    function removeSource(ref) {
      setDraft(d => { const n = { ...d }; delete n[ref]; return n; });
      if (expanded === ref) setExpanded(null);
    }
    async function save() {
      if (!draft) return;
      setSaving(true);
      try {
        const r = await api("/api/sources", { method: "POST", body: JSON.stringify({ profiles: Object.values(draft) }) });
        const profs = r.profiles || {};
        setSaved(profs); setDraft(profs);
        applyResolve(r);
        onToast("Source settings saved");
        loadStatus();
      } catch (e) { onToast(e.message, "error"); }
      setSaving(false);
    }
    async function backfill(ref) {
      const count = String(runCounts[ref] || draft[ref].max_messages_per_run || DEFAULT_BACKFILL_MESSAGES);
      setRunning(ref);
      try {
        const r = await api("/api/admin/source-pipelines/run", { method: "POST", body: JSON.stringify({ source_ref: ref, max_messages: count }) });
        onToast(`Backfill started for ${(draft[ref] || {}).title || ref}: scanning the newest ${count} messages. Follow it on the Jobs page.`);
        loadStatus();
      } catch (e) { onToast(e.message, "error"); }
      setRunning("");
    }
    async function backfillMetadata() {
      try {
        await api("/api/admin/telegram-metadata/backfill", { method: "POST", body: JSON.stringify({ limit: metaLimit }) });
        onToast("Metadata backfill started. Follow it on the Jobs page.");
        loadStatus();
      } catch (e) { onToast(e.message, "error"); }
    }

    const panel = {background:"var(--panel-2)",borderRadius:"var(--radius)",padding:16,marginBottom:16};
    const sectionLabel = {fontSize:11,fontWeight:700,textTransform:"uppercase",letterSpacing:".05em",color:"var(--muted)",margin:"14px 0 8px"};
    const grid = {display:"grid",gridTemplateColumns:"repeat(auto-fill,minmax(210px,1fr))",gap:10};
    const hint = t => <div style={{fontSize:11,color:"var(--muted)",marginTop:3}}>{t}</div>;
    const check = (ref, k, label, title, invert = false) => (
      <label title={title} style={{display:"flex",gap:8,alignItems:"center",cursor:"pointer",fontSize:13}}>
        <input type="checkbox" style={{accentColor:"var(--accent)"}}
          checked={invert ? draft[ref][k] === true : draft[ref][k] !== false}
          onChange={e => update(ref, { [k]: e.target.checked })} />
        {label}
      </label>
    );
    const text = (ref, k, label, opts = {}) => (
      <div>
        <label className="field-label">{label}</label>
        <input className="field" type={opts.type || "text"} inputMode={opts.numeric ? "numeric" : undefined}
          value={draft[ref][k] == null ? "" : draft[ref][k]} placeholder={opts.placeholder || ""}
          onChange={e => update(ref, { [k]: e.target.value })} />
        {opts.hint && hint(opts.hint)}
      </div>
    );
    const q = query.trim().toLowerCase();
    const shownDialogs = dialogs.filter(d => !q || String(d.title).toLowerCase().includes(q) || String(d.ref).toLowerCase().includes(q));
    const isAdded = d => !!(findRef(d.ref) || findRef(d.id));
    const kindOf = ref => { const d = dialogs.find(x => String(x.ref).toLowerCase() === ref.toLowerCase() || String(x.id) === ref); return d ? d.kind : (ref === "me" ? "saved" : ""); };
    const metaSummary = (meta && meta.summary) || {};

    if (loading && !draft) return <div style={{padding:24,color:"var(--muted)"}}>Loading…</div>;
    if (!draft) return (
      <div style={{padding:24}}><div className="empty"><div className="empty-icon">📡</div><div className="empty-title">Sources didn't load</div>
        <button className="btn btn-secondary btn-sm" onClick={load}>Try again</button></div></div>
    );

    return (
      <div style={{padding:24,maxWidth:980}}>
        <div style={{display:"flex",alignItems:"center",gap:8,marginBottom:6,flexWrap:"wrap"}}>
          <div style={{fontWeight:700,fontSize:18,flex:1}}>📡 Sources</div>
          <button className="btn btn-secondary btn-sm" onClick={() => setPicking(p => !p)}>{picking ? "Close picker" : "+ Add from Telegram"}</button>
          <button className="btn btn-secondary btn-sm" onClick={load} disabled={dirty} title={dirty ? "Save or discard your changes first" : "Reload sources and your conversation list"}>↻ Refresh</button>
          {dirty && <button className="btn btn-secondary btn-sm" onClick={() => setDraft(saved)}>Discard</button>}
          <button className="btn btn-primary btn-sm" onClick={save} disabled={!dirty || saving}>{saving ? "Saving…" : dirty ? "Save changes" : "Saved"}</button>
        </div>
        <div style={{fontSize:13,color:"var(--muted)",marginBottom:16}}>
          Choose which Telegram conversations TeleSaved downloads videos from, and set rules for each one. Changes apply after you save.
        </div>

        {picking && (
          <div style={panel}>
            <div style={{fontWeight:600,marginBottom:8}}>Your Telegram conversations</div>
            {dialogError && <div style={{fontSize:12,color:"var(--warning)",marginBottom:8}}>{dialogError}. You can still add a source by username, ID or link below.</div>}
            <input className="field" placeholder={`Search ${dialogs.length} conversations…`} value={query} onChange={e => setQuery(e.target.value)} style={{marginBottom:8}} />
            <div style={{maxHeight:320,overflowY:"auto",border:"1px solid var(--border)",borderRadius:"var(--radius)"}}>
              {shownDialogs.length === 0 && <div style={{padding:12,fontSize:13,color:"var(--muted)"}}>No conversations match.</div>}
              {shownDialogs.map(d => {
                const added = isAdded(d);
                return (
                  <div key={`${d.id}-${d.ref}`} style={{display:"flex",alignItems:"center",gap:10,padding:"8px 12px",borderBottom:"1px solid var(--border)"}}>
                    <span style={{fontSize:16}}>{SOURCE_KIND_ICON[d.kind] || "💬"}</span>
                    <div style={{flex:1,minWidth:0}}>
                      <div style={{fontWeight:600,overflow:"hidden",textOverflow:"ellipsis",whiteSpace:"nowrap"}}>{d.title}</div>
                      <div style={{fontSize:11.5,color:"var(--muted)"}}>{d.kind} · {d.ref}</div>
                    </div>
                    {added
                      ? <span className="chip chip-muted">Added ✓</span>
                      : <button className="btn btn-secondary btn-sm" onClick={() => addSource(d.ref, d.title)}>Add</button>}
                  </div>
                );
              })}
            </div>
            <div style={{display:"flex",gap:8,marginTop:10}}>
              <input className="field" style={{flex:1}} value={manual} onChange={e => setManual(e.target.value)}
                onKeyDown={e => { if (e.key === "Enter") addManual(); }}
                placeholder="Or type @username, a chat ID like -1001234567890, or a t.me link (comma-separate several)" />
              <button className="btn btn-secondary btn-sm" onClick={addManual} disabled={!manual.trim()}>Add</button>
            </div>
          </div>
        )}

        {refs.length === 0 && (
          <div className="empty"><div className="empty-icon">📡</div><div className="empty-title">No sources</div>
            <div style={{color:"var(--muted)",fontSize:13}}>Use “Add from Telegram” to pick a conversation. With none saved, TeleSaved falls back to Saved Messages.</div></div>
        )}

        {refs.map(ref => {
          const p = draft[ref];
          const open = expanded === ref;
          const isNew = !saved[ref];
          const stats = pipelines[ref.toLowerCase()];
          const blocked = p.enabled === false ? "This source is paused" : p.download_videos === false ? "Downloading is off for this source" : "";
          const unsavedHere = isNew || JSON.stringify(saved[ref]) !== JSON.stringify(p);
          const rs = resolve[ref] || {};
          const rsLabel = rs.state === "capped" ? `stopped after ${rs.attempts} tries`
            : rs.state === "flood_wait" ? `Telegram limit: wait ${rs.retry_after}s`
            : rs.state === "failing" ? `can't connect (${rs.attempts}/${rs.max_attempts || maxAttempts})` : "";
          return (
            <div key={ref} style={{border:"1px solid var(--border)",borderRadius:"var(--radius)",marginBottom:10,background:open ? "var(--panel-2)" : "transparent"}}>
              <div onClick={() => setExpanded(open ? null : ref)} style={{display:"flex",alignItems:"center",gap:12,padding:"10px 14px",cursor:"pointer"}}>
                <span style={{fontSize:16}}>{SOURCE_KIND_ICON[kindOf(ref)] || "💬"}</span>
                <div style={{flex:1,minWidth:0}}>
                  <div style={{fontWeight:600}}>{p.title || ref} {isNew && <span className="chip chip-orange" style={{marginLeft:6}}>new, unsaved</span>}</div>
                  <div style={{fontSize:12,color:"var(--muted)"}}>{ref} · {sourceRulesSummary(p)}{stats ? ` · ${stats.videos} videos` : ""}</div>
                </div>
                {rsLabel && <span className={`pill ${rs.state === "failing" ? "pill-orange" : "pill-red"}`} title={rs.last_error || ""}>{rsLabel}</span>}
                <span className={`pill ${p.enabled !== false ? "pill-green" : "pill-red"}`}>{p.enabled !== false ? "active" : "paused"}</span>
                <span style={{color:"var(--muted)"}}>{open ? "▾" : "▸"}</span>
              </div>

              {open && (
                <div style={{padding:"0 14px 14px"}}>
                  {rsLabel && !isNew && (
                    <div style={{display:"flex",alignItems:"center",gap:10,flexWrap:"wrap",padding:"8px 10px",margin:"4px 0 6px",border:"1px solid var(--border)",borderRadius:"var(--radius)",fontSize:12.5}}>
                      <div style={{flex:1,minWidth:220}}>
                        {rs.state === "capped" && <>TeleSaved couldn't reach this conversation after {rs.attempts} tries and has stopped trying on its own until the service restarts, so it can't trip Telegram's rate limit.</>}
                        {rs.state === "failing" && <>TeleSaved couldn't reach this conversation. It tries on its own at most {rs.max_attempts || maxAttempts} times per service run, with growing pauses between tries.</>}
                        {rs.state === "flood_wait" && <>Telegram asked TeleSaved to slow down. Nothing is retried, not even by hand, for {rs.retry_after} more seconds.</>}
                        {rs.last_error && <div style={{color:"var(--muted)",marginTop:3}}>Last error: {rs.last_error}</div>}
                      </div>
                      <button className="btn btn-secondary btn-sm" onClick={() => retrySource(ref)}
                        disabled={retrying === ref || rs.state === "flood_wait"}
                        title="Try to reach this conversation once now. This resets its automatic try count.">
                        {retrying === ref ? "Retrying…" : "↻ Retry now"}
                      </button>
                    </div>
                  )}
                  <div style={sectionLabel}>What to download</div>
                  <div style={{display:"flex",flexWrap:"wrap",gap:"8px 18px",marginBottom:10}}>
                    {check(ref, "enabled", "Source active", "Off pauses this source completely")}
                    {check(ref, "download_videos", "Download videos", "Off keeps the source listed but downloads nothing from it")}
                    {check(ref, "sync_enabled", "Scan history on startup", "On startup, scan this conversation and download anything new")}
                    {check(ref, "auto_tag", "Auto-tag", "Let the AI tag new videos from this source")}
                  </div>
                  <div style={grid}>
                    {text(ref, "start_date", "Only messages since", { type: "date", hint: "Skip anything posted before this date." })}
                    {text(ref, "lookback_days", "Only the last … days", { numeric: true, placeholder: "any age", hint: "Skip messages older than this." })}
                    {text(ref, "min_size_mb", "Minimum size (MB)", { numeric: true, placeholder: "no minimum" })}
                    {text(ref, "max_size_mb", "Maximum size (MB)", { numeric: true, placeholder: "no maximum" })}
                    {text(ref, "max_messages_per_run", "Messages scanned per run", { numeric: true, placeholder: "all", hint: "Newest first. Blank: the startup scan reads all history." })}
                    {text(ref, "destination_subdir", "Save into subfolder", { placeholder: "default folder", hint: "Inside the download directory." })}
                  </div>

                  <div style={sectionLabel}>Telegram details to keep</div>
                  <div style={{display:"flex",flexWrap:"wrap",gap:"8px 18px",marginBottom:10}}>
                    {check(ref, "preserve_telegram_metadata", "Save metadata file", "Write a metadata sidecar next to each video")}
                    {check(ref, "preserve_captions", "Captions")}
                    {check(ref, "preserve_sender", "Sender")}
                    {check(ref, "preserve_forwards", "Forwards")}
                    {check(ref, "preserve_replies", "Replies")}
                    {check(ref, "preserve_reactions", "Reactions")}
                    {check(ref, "apply_source_tag", "Tag videos with the source", "Add the source tag below to every video from here", true)}
                  </div>
                  <div style={grid}>
                    {text(ref, "title", "Display name")}
                    {p.apply_source_tag === true && text(ref, "source_tag", "Source tag")}
                    {text(ref, "notes", "Notes")}
                  </div>

                  <div style={{display:"flex",alignItems:"flex-end",gap:10,marginTop:16,flexWrap:"wrap"}}>
                    {canRun && (
                      <>
                        <div>
                          <label className="field-label">Backfill: scan the newest … messages</label>
                          <input className="field" inputMode="numeric" style={{width:200}}
                            value={runCounts[ref] != null ? runCounts[ref] : (p.max_messages_per_run || DEFAULT_BACKFILL_MESSAGES)}
                            onChange={e => setRunCounts(c => ({ ...c, [ref]: e.target.value }))} />
                        </div>
                        <button className="btn btn-primary btn-sm" onClick={() => backfill(ref)}
                          disabled={running === ref || unsavedHere || !!blocked}
                          title={unsavedHere ? "Save first: a backfill uses the saved rules" : blocked || "Download anything in that range not already in the library"}>
                          {running === ref ? "Starting…" : "▶ Backfill now"}
                        </button>
                      </>
                    )}
                    <div style={{flex:1}} />
                    <button className="btn btn-danger btn-sm" onClick={() => removeSource(ref)}>Remove source</button>
                  </div>
                  {canRun && hint(unsavedHere ? "Save your changes to enable backfill." : blocked ? `${blocked}, so a backfill would download nothing.` :
                    "Backfill rescans this conversation with the rules above. Videos already in the library are skipped.")}
                  {stats && (
                    <div style={{display:"flex",flexWrap:"wrap",gap:6,marginTop:10,fontSize:12}}>
                      <span className="chip chip-muted">{stats.videos} videos</span>
                      <span className="chip chip-muted">{stats.telegram_metadata} with Telegram details</span>
                      {stats.latest_message_date && <span className="chip chip-muted">newest {String(stats.latest_message_date).slice(0,10)}</span>}
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}

        {canRun && meta && (
          <div style={{...panel,marginTop:20}}>
            <div style={{fontWeight:600,marginBottom:4}}>Telegram details for existing videos</div>
            <div style={{fontSize:13,color:"var(--muted)",marginBottom:10}}>
              {metaSummary.with_telegram_metadata || 0} of {metaSummary.videos || 0} videos ({metaSummary.coverage_percent || 0}%) have their captions, sender and links saved.
              Backfill fetches them for up to the number of videos below.
            </div>
            <div style={{display:"flex",gap:8,alignItems:"center"}}>
              <input className="field" inputMode="numeric" style={{width:120}} value={metaLimit} onChange={e => setMetaLimit(e.target.value)} />
              <button className="btn btn-secondary btn-sm" onClick={backfillMetadata} disabled={!metaSummary.missing_telegram_metadata}>Backfill details</button>
            </div>
          </div>
        )}
      </div>
    );
  }

  /* ─────────── AdminReviewStudio ─────────── */
  // Each queue item carries why it was flagged (review_reasons/category/priority), the tags it currently
  // has (`tags` — exactly what Accept locks in as a manual override) and the AI scores behind them.
  const REVIEW_CATEGORY_HELP = {
    "Missing File":   "The index points at a file that is no longer on disk.",
    "Rule Flag":      "A tagging rule asked for a human to check this video.",
    "Conflict":       "The tags contradict each other (e.g. both Clip and Movie, or more than one orientation).",
    "No Tags":        "The video has no tags at all.",
    "No AI Data":     "The AI has not scored this video yet, so its tags are unverified.",
    "Low Confidence": "The AI's best guess for this video scored low, so its tags may be wrong.",
    "General Review": "Flagged for a general check.",
  };
  const PRIORITY_CHIP = { Critical: "chip-red", High: "chip-orange", Medium: "chip-orange", Low: "chip-muted" };
  const PROPOSAL_CATEGORY = "Model proposal";

  // AI Tag Studio phase 4: what a retrain proposes, grouped per tag and direction. Nothing changes a
  // video's tags until a person approves. One decision counts fully as training evidence; deciding
  // several at once counts at the bulk weight.
  function ModelProposals({ onToast, onChanged }) {
    const [data, setData] = useState(null);
    const [unticked, setUnticked] = useState(() => new Set());
    const [open, setOpen] = useState(() => new Set());
    const [busy, setBusy] = useState("");
    const [confirm, setConfirm] = useState(null);

    async function load() {
      try { setData(await api("/api/admin/review/proposals")); } catch (e) { onToast(e.message, "error"); }
    }
    useEffect(() => { load(); }, []);

    async function decide(ids, decision, key) {
      if (!ids.length) return;
      setBusy(key); setConfirm(null);
      try {
        const r = await api("/api/admin/review/proposals/decide", { method: "POST", body: JSON.stringify({ ids, decision }) });
        setData(r.proposals);
        const verb = decision === "approve" ? "Approved" : "Rejected";
        onToast(`${verb} ${r.applied}${r.bulk ? " (batch)" : ""}${r.stale ? ` · ${r.stale} no longer applied` : ""}`);
        onChanged && onChanged();
      } catch (e) { onToast(e.message, "error"); }
      setBusy("");
    }
    function toggle(set, setter, value) {
      const next = new Set(set);
      next.has(value) ? next.delete(value) : next.add(value);
      setter(next);
    }

    const hint = { fontSize:12, color:"var(--muted)", lineHeight:1.6 };
    if (!data) return <div style={hint}>Loading proposals…</div>;
    if (!data.groups.length) return (
      <div className="empty"><div className="empty-icon">✓</div>
        <div className="empty-title">No model proposals</div>
        <div style={hint}>Retrain on AI Tag Studio → Learning to get proposals from tags whose model beats the prompts.</div></div>
    );
    return (
      <div style={{display:"grid",gap:14,maxWidth:980}}>
        {confirm && <ConfirmModal message={confirm.message} confirmLabel={confirm.label} confirmClass={confirm.cls}
                                  onConfirm={() => decide(confirm.ids, confirm.decision, confirm.key)} onCancel={() => setConfirm(null)} />}
        <div style={hint}>
          From model v{data.model_version}. Each group is one tag and one direction, closest to the threshold first.
          <b> Approve</b> applies the change like a manual edit, so the video's tags become person-decided. <b>Reject</b> leaves the tags as they are.
          Every decision trains the next model. One at a time counts fully; several at once count at the bulk weight ({data.bulk_weight}).
          Untick videos to leave them out of a group decision.
        </div>
        {data.groups.map(g => {
          const key = `${g.tag}|${g.direction}`;
          const ticked = g.items.filter(i => !unticked.has(i.id)).map(i => i.id);
          const isOpen = open.has(key);
          const shown = isOpen ? g.items : g.items.slice(0, 12);
          const add = g.direction === "add";
          const color = add ? "var(--accent)" : "var(--danger)";
          const what = `${add ? "add" : "remove"} ${g.tag} ${add ? "to" : "from"} ${ticked.length} video${ticked.length !== 1 ? "s" : ""}`;
          return (
            <div key={key} style={{background:"var(--panel-2)",borderRadius:"var(--radius)",padding:14,borderLeft:`3px solid ${color}`}}>
              <div style={{display:"flex",gap:8,alignItems:"center",flexWrap:"wrap",marginBottom:8}}>
                <span style={{fontWeight:700}}>{g.tag}</span>
                <span className={"chip " + (add ? "chip-green" : "chip-red")}>{add ? "add" : "remove"}</span>
                <span style={hint}>{g.count} video{g.count !== 1 ? "s" : ""} · threshold {g.threshold}</span>
                <div style={{flex:1}} />
                <button className="btn btn-secondary btn-sm" onClick={() => {
                  const next = new Set(unticked);
                  const all = g.items.every(i => !next.has(i.id));
                  g.items.forEach(i => all ? next.add(i.id) : next.delete(i.id));
                  setUnticked(next);
                }}>{g.items.every(i => !unticked.has(i.id)) ? "Untick all" : "Tick all"}</button>
                <button className="btn btn-primary btn-sm" disabled={!ticked.length || !!busy}
                        onClick={() => setConfirm({ ids: ticked, decision: "approve", key: key + "|a", label: "Approve", cls: "btn-primary",
                                                    message: `Approve: ${what}? Their tags become person-decided.` })}>
                  {busy === key + "|a" ? "Approving…" : `Approve ${ticked.length}`}
                </button>
                <button className="btn btn-secondary btn-sm" disabled={!ticked.length || !!busy}
                        onClick={() => setConfirm({ ids: ticked, decision: "reject", key: key + "|r", label: "Reject", cls: "btn-warning",
                                                    message: `Reject: don't ${what}? Their tags stay as they are, and the model learns from it.` })}>
                  {busy === key + "|r" ? "Rejecting…" : `Reject ${ticked.length}`}
                </button>
              </div>
              <div style={{display:"grid",gridTemplateColumns:"repeat(auto-fill,minmax(150px,1fr))",gap:10}}>
                {shown.map(i => {
                  const on = !unticked.has(i.id);
                  return (
                    <div key={i.id} style={{background:"var(--panel)",borderRadius:"var(--radius)",overflow:"hidden",opacity:on ? 1 : .45}}>
                      <a href={"#/item/" + encodeURIComponent(i.path)} title={i.filename} style={{display:"block"}}>
                        <img src={i.thumb_url} alt="" loading="lazy" onError={e => { e.currentTarget.style.visibility = "hidden"; }}
                             style={{width:"100%",aspectRatio:"16/9",objectFit:"cover",display:"block",background:"#0a0e14"}} />
                      </a>
                      <div style={{padding:"6px 8px",fontSize:12}}>
                        <label style={{display:"flex",gap:6,alignItems:"center",cursor:"pointer"}}>
                          <input type="checkbox" checked={on} onChange={() => toggle(unticked, setUnticked, i.id)} />
                          <span style={{overflow:"hidden",textOverflow:"ellipsis",whiteSpace:"nowrap"}}>{i.filename}</span>
                        </label>
                        <div style={{...hint,fontVariantNumeric:"tabular-nums"}} title={`Prompts ${i.prompt_score.toFixed(3)} · learned ${i.learned_score.toFixed(3)}`}>
                          score <b style={{color}}>{i.score.toFixed(3)}</b> · prompts {i.prompt_score.toFixed(3)}
                        </div>
                        <div style={{display:"flex",gap:4,marginTop:4}}>
                          <button className="btn btn-primary btn-sm" style={{flex:1}} disabled={!!busy} onClick={() => decide([i.id], "approve", "one" + i.id)}>Approve</button>
                          <button className="btn btn-secondary btn-sm" style={{flex:1}} disabled={!!busy} onClick={() => decide([i.id], "reject", "one" + i.id)}>Reject</button>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
              {g.items.length > 12 && (
                <button className="btn btn-secondary btn-sm" style={{marginTop:8}} onClick={() => toggle(open, setOpen, key)}>
                  {isOpen ? "Show fewer" : `Show all ${g.items.length}`}
                </button>
              )}
            </div>
          );
        })}
      </div>
    );
  }

  // TeleSaved serves originals and never transcodes. A video whose codec the browser can't decode
  // (often HEVC/H.265 from phones: Firefox never, Chrome only with hardware support) plays its
  // audio over a black box. ReviewPlayer notices that and names the codec. When TeleSaved has a
  // browser-playable copy (Administration → System → Browser playback copies) it plays that instead,
  // and it can ask for one for this video.
  function ReviewPlayer({ item }) {
    const videoRef = useRef(null);
    const [media, setMedia] = useState(null);
    const [playback, setPlayback] = useState(null);
    const [loaded, setLoaded] = useState(false);
    const [noPicture, setNoPicture] = useState(false);
    const [requesting, setRequesting] = useState(false);

    async function loadMedia() {
      try {
        const r = await api(`/api/item/${encodeURIComponent(item.path)}/media`);
        setMedia(r.media || null); setPlayback(r.playback || null);
      } catch (e) { /* the player still works without codec details */ }
      setLoaded(true);
    }
    useEffect(() => { loadMedia(); }, [item.path]);
    const making = playback && (playback.status === "queued" || playback.status === "encoding");
    useInterval(loadMedia, making ? 5000 : null);

    async function requestCopy() {
      setRequesting(true);
      try {
        const r = await api(`/api/item/${encodeURIComponent(item.path)}/playback-copy`, { method: "POST" });
        setPlayback(r.playback || null);
      } catch (e) { setPlayback({ status: "failed", error: e.message }); }
      setRequesting(false);
    }

    function checkPicture() {
      const v = videoRef.current;
      if (!v || noPicture) return;
      // Metadata is in but the browser kept no video track, or frames never decode.
      const quality = v.getVideoPlaybackQuality ? v.getVideoPlaybackQuality() : null;
      const noFrames = quality && v.currentTime > 1 && quality.totalVideoFrames === 0;
      if ((v.readyState >= 1 && v.videoWidth === 0 && v.videoHeight === 0) || noFrames) setNoPicture(true);
    }
    function onError() {
      const v = videoRef.current;
      if (v && v.error && v.error.code === 4) setNoPicture(true); // MEDIA_ERR_SRC_NOT_SUPPORTED
    }

    const support = media && media.browser_support;
    const codec = (media && media.video_codec_label) || "";
    const dims = media && media.width ? ` ${media.width}×${media.height}` : "";
    const copyUrl = playback && playback.status === "ready" ? playback.url : "";
    const warn = !copyUrl && (noPicture || support === "unsupported" || support === "none");
    const why = support === "none"
      ? "This file has no video track: it is audio only."
      : `This browser can't decode this video's codec${codec ? ` (${codec}${dims})` : ""}, so only the audio plays.`;
    const src = copyUrl || item.file_url;
    const copyAction = support !== "none" && playback && (
      making ? <div style={{marginTop:6}}>⏳ Making a browser-playable copy… it plays here as soon as it is ready.</div>
      : <div style={{marginTop:6}}>
          {playback.status === "failed" && <div style={{color:"var(--danger)",marginBottom:4}}>The last copy failed: {playback.error || "see the log"}</div>}
          <button className="btn btn-secondary btn-sm" onClick={requestCopy} disabled={requesting}
                  title="Encode an H.264 copy that every browser plays. The original stays untouched.">
            {requesting ? "Queuing…" : "🎞 Make a playable copy"}
          </button>
        </div>
    );
    return (
      <>
        {loaded
          ? <video ref={videoRef} key={src} src={src} poster={item.thumb_url} controls preload="metadata"
              data-testid="review-player" onLoadedMetadata={checkPicture} onTimeUpdate={checkPicture} onError={onError}
              style={{width:"100%",maxHeight:420,background:"#000",borderRadius:"var(--radius)",marginBottom:6}} />
          : <img src={item.thumb_url} alt="" style={{width:"100%",maxHeight:420,objectFit:"contain",background:"#000",borderRadius:"var(--radius)",marginBottom:6}} />}
        {copyUrl && (
          <div data-testid="review-playback-copy" style={{fontSize:11,color:"var(--muted)",marginBottom:12}}>
            Playing a browser-friendly H.264 copy{codec ? ` of the ${codec}${dims} original` : ""}. <a href={item.file_url} download>Download original</a>
          </div>
        )}
        {!copyUrl && (warn || support === "limited") && (
          <div data-testid="review-codec-warning" style={{fontSize:12,marginBottom:12,padding:"8px 10px",borderRadius:"var(--radius)",
               border:`1px solid ${warn ? "var(--danger)" : "var(--warning)"}`,background:"var(--panel-2)"}}>
            {warn ? <b>{why}</b>
                  : <>Encoded as <b>{codec}{dims}</b>. Some browsers (Firefox, and Chrome without hardware support) play only its audio.</>}
            {support !== "none" && <> TeleSaved serves the original file and does not convert it. Open it in a player such as VLC, or in a browser that supports {codec || "this codec"}. </>}
            {support !== "none" && <a href={item.file_url} download>Download original</a>}
            {copyAction}
          </div>
        )}
        {!copyUrl && !warn && support !== "limited" && (
          <div style={{fontSize:11,color:"var(--muted)",marginBottom:12,minHeight:6}}>{codec}{dims}</div>
        )}
      </>
    );
  }

  function AdminReviewStudio({ onToast, permissions }) {
    const [item, setItem] = useState(null);
    const [summary, setSummary] = useState(null);
    const [loading, setLoading] = useState(true);
    const [acting, setActing] = useState(false);
    const [showProposals, setShowProposals] = useState(false);

    async function loadNext() {
      setLoading(true); setItem(null);
      try {
        const r = await api("/api/admin/review/studio");
        // Studio returns the whole prioritised queue; review it one item at a time.
        setItem((r.items || [])[0] || null);
        setSummary({ count: r.count || 0, skipped: r.skipped_count || 0, categories: r.categories || {},
                     proposals: (r.proposals && r.proposals.count) || 0 });
      } catch (e) { onToast(e.message, "error"); }
      setLoading(false);
    }
    useEffect(() => { loadNext(); }, []);

    async function act(action) {
      if (!item || acting) return;
      setActing(true);
      try {
        await api(`/api/review/${encodeURIComponent(item.path)}/${action}`, { method: "POST" });
        onToast(action === "accept" ? "Tags confirmed ✓" : "Skipped — hidden from the queue");
        await loadNext();
      } catch (e) { onToast(e.message, "error"); }
      setActing(false);
    }

    const tags = (item && item.tags) || [];
    const category = (item && item.review_category) || "General Review";
    const priority = (item && item.review_priority && item.review_priority.label) || "Low";
    const missing = item && (category === "Missing File" || item.exists === false);
    const scores = item ? Object.entries(item.score_map || {})
      .map(([t, v]) => [t, Number(v) || 0]).sort((a, b) => b[1] - a[1]).slice(0, 6) : [];
    const sectionLabel = {fontSize:11,fontWeight:700,textTransform:"uppercase",letterSpacing:".05em",color:"var(--muted)",marginBottom:6};

    return (
      <div style={{padding:24}}>
        <div style={{fontWeight:700,fontSize:18,marginBottom:6}}>🔍 Review Studio</div>
        <div style={{fontSize:13,color:"var(--muted)",marginBottom:12,maxWidth:720}}>
          Videos land here when their tags may be wrong or incomplete. For each one, check the tags below:
          <b> Accept</b> confirms the current tags are correct and locks them in so the AI won't change them;
          <b> Skip</b> leaves the tags as they are and hides the video from this queue.
        </div>
        {summary && (summary.count > 0 || summary.proposals > 0) && (
          <div style={{display:"flex",flexWrap:"wrap",gap:6,marginBottom:16,fontSize:12,alignItems:"center"}}>
            <span style={{fontWeight:600}}>{summary.count} to review{summary.skipped ? ` · ${summary.skipped} skipped` : ""}:</span>
            {Object.entries(summary.categories).filter(([c]) => c !== PROPOSAL_CATEGORY)
              .map(([c, n]) => <span key={c} className="chip chip-muted">{c} {n}</span>)}
            {summary.proposals > 0 && (
              <button className={"chip " + (showProposals ? "chip-green" : "chip-orange")} style={{cursor:"pointer",border:"none"}}
                      title="Tag changes the learned model proposes" onClick={() => setShowProposals(!showProposals)}>
                {PROPOSAL_CATEGORY} {summary.proposals} {showProposals ? "· back to queue" : "→"}
              </button>
            )}
          </div>
        )}
        {showProposals && <ModelProposals onToast={onToast} onChanged={loadNext} />}
        {!showProposals && loading && <div style={{color:"var(--muted)"}}>Loading…</div>}
        {!showProposals && !loading && !item && (
          <div className="empty"><div className="empty-icon">✓</div><div className="empty-title">All caught up — nothing to review</div></div>
        )}
        {!showProposals && item && (
          <div style={{maxWidth:720}}>
            <div style={{border:"1px solid var(--warning)",borderRadius:"var(--radius)",padding:12,marginBottom:14,background:"rgba(224,155,46,0.08)"}}>
              <div style={{display:"flex",gap:8,alignItems:"center",marginBottom:6}}>
                <span style={{fontWeight:700}}>Why it's here: {category}</span>
                <span className={"chip " + (PRIORITY_CHIP[priority] || "chip-muted")}>{priority} priority</span>
              </div>
              <div style={{fontSize:13,marginBottom:6}}>{REVIEW_CATEGORY_HELP[category] || REVIEW_CATEGORY_HELP["General Review"]}</div>
              {(item.review_reasons || []).length > 0 && (
                <ul style={{margin:"0 0 6px 18px",padding:0,fontSize:12,color:"var(--muted)"}}>
                  {item.review_reasons.map(r => <li key={r}>{r}</li>)}
                </ul>
              )}
              {item.suggested_action && <div style={{fontSize:12}}>Suggested: <b>{item.suggested_action}</b></div>}
            </div>

            {missing
              ? <img src={item.thumb_url} alt={item.filename} style={{width:"100%",borderRadius:"var(--radius)",marginBottom:12,opacity:.5}} />
              : <ReviewPlayer key={item.path} item={item} />}
            <div style={{fontWeight:600,marginBottom:4,wordBreak:"break-all"}}>{item.filename}</div>
            <div style={{fontSize:12,color:"var(--muted)",marginBottom:14}}>
              {item.size_human} · {fmt(item.duration)} · {item.source || "—"}
            </div>

            <div style={sectionLabel}>Current tags — what Accept will confirm</div>
            <div style={{marginBottom:14,display:"flex",flexWrap:"wrap",gap:6}}>
              {tags.length > 0
                ? tags.map(t => <span key={t} className="chip">{t}</span>)
                : <span style={{fontSize:13,color:"var(--warning)"}}>No tags — accepting would confirm this video has none. Use Edit Tags first.</span>}
            </div>

            {scores.length > 0 && (
              <>
                <div style={sectionLabel}>AI scores</div>
                <div style={{display:"grid",gridTemplateColumns:"140px 1fr 48px",gap:"4px 10px",alignItems:"center",fontSize:12,marginBottom:14}}>
                  {scores.map(([t, v]) => (
                    <React.Fragment key={t}>
                      <span>{t}{tags.includes(t) ? " ✓" : ""}</span>
                      <div style={{height:6,background:"var(--panel-2)",borderRadius:3,overflow:"hidden"}}>
                        <div style={{width:`${Math.round(Math.min(Math.max(v,0),1)*100)}%`,height:"100%",background:"var(--accent)"}} />
                      </div>
                      <span style={{textAlign:"right",color:"var(--muted)"}}>{Math.round(Math.min(Math.max(v,0),1)*100)}%</span>
                    </React.Fragment>
                  ))}
                </div>
              </>
            )}
            {item.display_tags && item.display_tags.length > 0 && (
              <>
                <div style={sectionLabel}>Detected signals</div>
                <div style={{marginBottom:14,display:"flex",flexWrap:"wrap",gap:6}}>
                  {item.display_tags.map(t => <span key={t} className="chip chip-muted">{t}</span>)}
                </div>
              </>
            )}

            <div style={{display:"flex",gap:10,marginBottom:6}}>
              <button className="btn btn-primary" style={{flex:1}} onClick={() => act("accept")} disabled={acting || missing || tags.length === 0}
                title={missing ? "The file is missing — nothing to confirm" : tags.length === 0 ? "Add tags first" : "These tags are correct — lock them in"}>
                ✓ Accept these tags
              </button>
              <button className="btn btn-secondary" style={{flex:1}} onClick={() => act("skip")} disabled={acting}
                title="Leave the tags unchanged and hide this video from the queue">→ Skip</button>
              <button className="btn btn-secondary" onClick={() => { window.location.hash = "#/item/" + encodeURIComponent(item.path); }}
                title="Open the video page to change its tags">✎ Edit Tags</button>
            </div>
            <div style={{fontSize:11,color:"var(--muted)",marginBottom:16}}>
              {missing ? "The file is missing, so there is nothing to accept. Skip it, or remove the stale entry from the index." :
                "Wrong tags? Use Edit Tags to fix them on the video page — saving there also removes it from this queue."}
            </div>
            {hasPerm(permissions, "tags.manage") && (
              <SuggestTagInline path={encodeURIComponent(item.path)} onToast={onToast} />
            )}
          </div>
        )}
      </div>
    );
  }

  /* ─────────── AdminTagManagement ─────────── */
  /* ─────────── AI Tag Studio (phase 1) ─────────── */
  // Spec: _bmad-output/specs/spec-ai-tag-studio/. Data: /api/admin/tag-studio/* (read-only) plus the
  // existing /api/tags routes for vocabulary edits, suggestions and display mappings.
  const PERSON_LABELS = ["user_added","user_confirmed","user_corrected","bulk_added","bulk_confirmed","bulk_corrected"];

  function ScoreHistogram({ hist, max, threshold, width = 150, height = 34 }) {
    const peak = Math.max(1, ...hist);
    const bw = width / hist.length;
    const tx = threshold != null ? Math.min(width, Math.max(0, threshold / max * width)) : null;
    return (
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img"
           aria-label={`Score distribution${threshold != null ? `, threshold ${threshold}` : ""}`} style={{display:"block"}}>
        {hist.map((n, i) => {
          const h = n ? Math.max(2, n / peak * (height - 4)) : 0;
          const above = tx != null && (i + 1) * bw > tx;
          return <rect key={i} x={i * bw + 0.5} y={height - h} width={Math.max(1, bw - 1)} height={h} rx="1"
                       fill={above ? "var(--accent)" : "var(--muted)"} opacity={above ? 0.9 : 0.45} />;
        })}
        {tx != null && <line x1={tx} x2={tx} y1="0" y2={height} stroke="var(--warning)" strokeWidth="2" strokeDasharray="3 2" />}
      </svg>
    );
  }

  function fmtEta(seconds) {
    const s = Math.max(0, Math.round(seconds || 0));
    if (s < 90) return `${s} s`;
    const m = Math.round(s / 60);
    if (m < 90) return `${m} min`;
    const h = Math.floor(m / 60), rest = m % 60;
    return rest ? `${h} h ${rest} min` : `${h} h`;
  }

  function rescoreLine(est) {
    if (!est) return "";
    const basis = est.basis === "measured" ? "based on your last rescore" : `a rough guess at ${est.seconds_per_video} s per video`;
    return `${est.videos} video${est.videos !== 1 ? "s" : ""}, about ${fmtEta(est.estimated_seconds)} (${basis})`;
  }

  const pctOrDash = v => v == null ? "—" : `${Math.round(v * 100)}%`;

  // What a tag's learned model learned from and how it does on held-out decisions (CAP-6).
  function LearningDetail({ data, hint }) {
    if (!data) return <div style={hint}>Loading…</div>;
    if (!data.learnable) return <div style={hint}>Give this tag prompts first: the learned model blends into the AI's prompt score.</div>;
    const m = data.model, ev = data.current_evidence;
    const line = (label, value) => <div style={{display:"flex",justifyContent:"space-between",gap:12}}><span style={{color:"var(--muted)"}}>{label}</span><span>{value}</span></div>;
    return (
      <div style={{fontSize:12.5,lineHeight:1.7,fontVariantNumeric:"tabular-nums"}}>
        {m ? (
          <>
            <div style={{...hint,marginBottom:4}}>{m.status_text}{m.status === "needs_evidence" && m.needs && ` Needs ${m.needs.positive} more "has it" and ${m.needs.negative} more "doesn't" decisions with a stored embedding.`}</div>
            {line("Learned from, one by one", `${m.evidence.single_positive} has it · ${m.evidence.single_negative} doesn't`)}
            {line(`Learned from, in bulk (×${m.bulk_weight})`, `${m.evidence.bulk_positive} has it · ${m.evidence.bulk_negative} doesn't`)}
            {m.held_out > 0 && line(`Agreement on ${m.held_out} held-out decisions`, <>prompts {pctOrDash(m.agreement.prompt)} → with learning <b>{pctOrDash(m.agreement.blended)}</b></>)}
            {line("Share of the score", `${Math.round((m.share || 0) * 100)}%`)}
            <div style={{...hint,marginTop:4}}>Model v{m.version}, trained {String(m.trained_at || "").replace("T", " ").slice(0, 16)}. Used for newly downloaded videos; existing videos change only through proposals approved in Review Studio.</div>
          </>
        ) : <div style={hint}>Not trained yet. Retrain from the <b>Learning</b> tab.</div>}
        {ev && (!m || ev.positive !== m.evidence.positive || ev.negative !== m.evidence.negative) && (
          <div style={{...hint,marginTop:4}}>Decisions now: {ev.positive} has it · {ev.negative} doesn't (minimum {data.min_positive} each). Retrain to use them.</div>
        )}
      </div>
    );
  }

  // Threshold, weight, learning and prompts for one tag (phases 2–3: CAP-3, CAP-4, CAP-6, CAP-15).
  function TagTuner({ row, histMax, onToast, onChanged }) {
    const [threshold, setThreshold] = useState(row.threshold ?? 0.3);
    const [preview, setPreview] = useState(null);
    const [previewing, setPreviewing] = useState(false);
    const [applyConfirm, setApplyConfirm] = useState(false);
    const [applying, setApplying] = useState(false);
    const [weight, setWeight] = useState(row.weight ?? 1);
    const [weightNote, setWeightNote] = useState(null);
    const [weightPreview, setWeightPreview] = useState(null);
    const [weightConfirm, setWeightConfirm] = useState(false);
    const [learning, setLearning] = useState(null);
    const [prompts, setPrompts] = useState(null);    // {prompts, defaults, customized, custom, max_prompts, max_length}
    const [draft, setDraft] = useState([]);
    const [estimate, setEstimate] = useState(null);
    const [busy, setBusy] = useState("");
    const tagUrl = `/api/admin/tag-studio/tags/${encodeURIComponent(row.tag)}`;

    useEffect(() => { setThreshold(row.threshold ?? 0.3); setWeight(row.weight ?? 1); }, [row.tag, row.threshold, row.weight]);
    useEffect(() => { loadPrompts(); loadLearning(); setWeightNote(null); setEstimate(null); }, [row.tag]);
    async function loadPrompts() {
      try { const r = await api(`${tagUrl}/prompts`); setPrompts(r); setDraft(r.prompts.length ? r.prompts : [""]); }
      catch (e) { onToast(e.message, "error"); }
    }

    // Live preview: counted from stored scores by the same code the apply uses.
    const moved = Number(threshold) !== Number(row.threshold);
    useEffect(() => {
      if (!moved || threshold === "") { setPreview(null); return; }
      setPreviewing(true);
      const t = setTimeout(async () => {
        try { setPreview(await api(`${tagUrl}/threshold/preview`, { method: "POST", body: JSON.stringify({ threshold: Number(threshold) }) })); }
        catch (e) { onToast(e.message, "error"); }
        setPreviewing(false);
      }, 300);
      return () => clearTimeout(t);
    }, [threshold, row.tag, row.threshold]);

    async function applyThreshold() {
      setApplyConfirm(false); setApplying(true);
      try {
        const r = await api(`${tagUrl}/threshold`, { method: "POST", body: JSON.stringify({ threshold: Number(threshold) }) });
        onToast(`Threshold ${r.threshold} applied: +${r.gained} gained, −${r.lost} lost${r.person_kept ? `, ${r.person_kept} person-set kept` : ""}`);
        setPreview(null); onChanged();
      } catch (e) { onToast(e.message, "error"); }
      setApplying(false);
    }
    // Weight preview (phase 3, CAP-4): videos with stored raw scores re-score instantly.
    const weightMoved = weight !== "" && Number(weight) !== Number(row.weight);
    useEffect(() => {
      if (!weightMoved) { setWeightPreview(null); return; }
      const t = setTimeout(async () => {
        try { setWeightPreview(await api(`${tagUrl}/weight/preview`, { method: "POST", body: JSON.stringify({ weight: Number(weight) }) })); }
        catch (e) { setWeightPreview(null); }
      }, 300);
      return () => clearTimeout(t);
    }, [weight, row.tag, row.weight]);
    async function saveWeight() {
      setWeightConfirm(false); setBusy("weight");
      try {
        const r = await api(`${tagUrl}/weight`, { method: "POST", body: JSON.stringify({ weight: Number(weight) }) });
        setWeightNote(r); setWeightPreview(null);
        onToast(`Weight ${r.weight} applied: ${r.instant} re-scored (+${r.gained} / −${r.lost})`); onChanged();
      } catch (e) { onToast(e.message, "error"); }
      setBusy("");
    }
    async function loadLearning() {
      try { setLearning(await api(`${tagUrl}/learning`)); } catch (e) { setLearning(null); }
    }
    const cleanDraft = draft.map(p => p.trim()).filter(Boolean);
    async function estimatePrompts() {
      setBusy("estimate"); setEstimate(null);
      try { setEstimate(await api(`${tagUrl}/prompts/estimate`, { method: "POST", body: JSON.stringify({ prompts: cleanDraft }) })); }
      catch (e) { onToast(e.message, "error"); }
      setBusy("");
    }
    async function savePrompts() {
      setBusy("prompts");
      try {
        const r = await api(`${tagUrl}/prompts`, { method: "POST", body: JSON.stringify({ prompts: cleanDraft }) });
        setPrompts(r); setDraft(r.prompts); onToast("Prompts saved. Newly processed videos use them now."); onChanged();
      } catch (e) { onToast(e.message, "error"); }
      setBusy("");
    }
    async function restorePrompts() {
      setBusy("prompts");
      try {
        const r = await api(`${tagUrl}/prompts`, { method: "DELETE" });
        setPrompts(r); setDraft(r.prompts.length ? r.prompts : [""]); setEstimate(null);
        onToast(r.prompts.length ? "Default prompts restored" : "Prompts removed: the tag is manual only again"); onChanged();
      } catch (e) { onToast(e.message, "error"); }
      setBusy("");
    }

    if (row.duration_based) {
      return <div style={{fontSize:12,color:"var(--muted)",marginBottom:12}}>{row.tag} comes from the video's length (Clip up to 4:59, Movie from 5:00), so it has no threshold, weight or prompts to tune.</div>;
    }
    const W = 420;
    const max = histMax || 1.5;
    const draftChanged = prompts && JSON.stringify(cleanDraft) !== JSON.stringify(prompts.prompts);
    const section = { background:"var(--panel)", borderRadius:"var(--radius)", padding:12, flex:"1 1 300px", minWidth:280 };
    const head = { fontWeight:600, fontSize:13, marginBottom:6 };
    const hint = { fontSize:12, color:"var(--muted)", lineHeight:1.5 };
    return (
      <div style={{display:"flex",gap:12,flexWrap:"wrap",marginBottom:14}}>
        {applyConfirm && preview && (
          <ConfirmModal message={`Set ${row.label}'s threshold to ${Number(threshold).toFixed(2)}? ${preview.gain} video${preview.gain !== 1 ? "s" : ""} gain the tag and ${preview.lose} lose it.${preview.person_kept ? ` ${preview.person_kept} video${preview.person_kept !== 1 ? "s" : ""} whose tags a person set stay as they are.` : ""}`}
                        onConfirm={applyThreshold} onCancel={() => setApplyConfirm(false)} confirmLabel="Apply" confirmClass="btn-primary" />
        )}
        <div style={{...section, flex:"2 1 440px"}}>
          <div style={head}>Threshold</div>
          {row.scores.count > 0 ? (
            <div style={{width:W,maxWidth:"100%"}}>
              <ScoreHistogram hist={row.scores.histogram} max={max} threshold={Number(threshold)} width={W} height={70} />
              <input type="range" min={0} max={max} step={0.01} value={threshold} onChange={e => setThreshold(Number(e.target.value))}
                     aria-label={`${row.label} threshold`} style={{width:"100%",margin:"4px 0 0"}} />
            </div>
          ) : <div style={hint}>No stored scores yet. Videos get scores when they're processed.</div>}
          <div style={{display:"flex",alignItems:"center",gap:8,flexWrap:"wrap",marginTop:6}}>
            <input className="field" type="number" min={0} max={1.5} step={0.01} value={threshold} onChange={e => setThreshold(e.target.value === "" ? "" : Number(e.target.value))} style={{width:90}} />
            <span style={hint}>now {row.threshold ?? "—"} · default {row.default_threshold ?? "—"}</span>
            <div style={{flex:1}} />
            {moved && <button className="btn btn-secondary btn-sm" onClick={() => setThreshold(row.threshold)}>Undo</button>}
            <button className="btn btn-primary btn-sm" disabled={!moved || !preview || previewing || applying} onClick={() => setApplyConfirm(true)}>
              {applying ? "Applying…" : "Apply to library"}
            </button>
          </div>
          {moved && (
            <div style={{fontSize:13,marginTop:8,fontVariantNumeric:"tabular-nums"}}>
              {previewing || !preview ? <span style={{color:"var(--muted)"}}>Counting…</span> : (
                <>
                  <span style={{color:"var(--accent)",fontWeight:600}}>+{preview.gain} gain</span>{" · "}
                  <span style={{color:"var(--danger)",fontWeight:600}}>−{preview.lose} lose</span>
                  {preview.person_kept > 0 && <span style={{color:"var(--muted)"}}> · {preview.person_kept} person-set kept</span>}
                  {preview.unscored > 0 && <span style={{color:"var(--muted)"}}> · {preview.unscored} without a score unchanged</span>}
                  {(preview.gain_sample.length > 0 || preview.lose_sample.length > 0) && (
                    <div style={{display:"flex",gap:6,flexWrap:"wrap",marginTop:8}}>
                      {[...preview.gain_sample.slice(0, 6).map(v => ({...v, dir:"+"})), ...preview.lose_sample.slice(0, 6).map(v => ({...v, dir:"−"}))].map(v => (
                        <a key={v.dir + v.path} href={"#/item/" + encodeURIComponent(v.path)} title={`${v.dir === "+" ? "Gains" : "Loses"} the tag · ${v.filename} · ${v.score != null ? Number(v.score).toFixed(3) : ""}`}
                           style={{position:"relative",display:"block",width:72,borderRadius:4,overflow:"hidden",outline:`2px solid ${v.dir === "+" ? "var(--accent)" : "var(--danger)"}`}}>
                          <img src={v.thumb_url} alt="" loading="lazy" onError={e => { e.currentTarget.style.visibility = "hidden"; }} style={{width:"100%",aspectRatio:"16/9",objectFit:"cover",display:"block",background:"#0a0e14"}} />
                          <span style={{position:"absolute",top:1,left:3,fontSize:11,fontWeight:700,textShadow:"0 0 3px #000"}}>{v.dir}</span>
                        </a>
                      ))}
                    </div>
                  )}
                </>
              )}
            </div>
          )}
          <div style={{...hint,marginTop:8}}>Applying re-tags every video from its stored score in seconds. No frames are re-read, and videos whose tags a person set never change.</div>
        </div>

        <div style={section}>
          {weightConfirm && weightPreview && (
            <ConfirmModal message={`Set ${row.label}'s weight to ${Number(weight)}? ${weightPreview.instant} video${weightPreview.instant !== 1 ? "s" : ""} re-score now: ${weightPreview.gain} gain the tag and ${weightPreview.lose} lose it.${weightPreview.person_kept ? ` ${weightPreview.person_kept} whose tags a person set stay as they are.` : ""}${weightPreview.needs_rescore ? ` ${weightPreview.needs_rescore} older video${weightPreview.needs_rescore !== 1 ? "s" : ""} keep their scores until a full rescore.` : ""}`}
                          onConfirm={saveWeight} onCancel={() => setWeightConfirm(false)} confirmLabel="Apply" confirmClass="btn-primary" />
          )}
          <div style={head}>Weight</div>
          <div style={{display:"flex",gap:8,alignItems:"center"}}>
            <input className="field" type="number" min={0.1} max={3} step={0.01} value={weight} onChange={e => setWeight(e.target.value)} style={{width:90}} />
            <span style={hint}>default {row.default_weight ?? "—"}</span>
            <div style={{flex:1}} />
            {weightMoved && <button className="btn btn-secondary btn-sm" onClick={() => setWeight(row.weight)}>Undo</button>}
            <button className="btn btn-primary btn-sm" disabled={busy === "weight" || !weightMoved || !weightPreview} onClick={() => setWeightConfirm(true)}>Apply weight</button>
          </div>
          {weightMoved && (
            <div style={{fontSize:13,marginTop:8,fontVariantNumeric:"tabular-nums"}}>
              {!weightPreview ? <span style={{color:"var(--muted)"}}>Counting…</span> : (
                <>
                  <div>
                    <b>Instant:</b> {weightPreview.instant} video{weightPreview.instant !== 1 ? "s" : ""} with stored raw scores{" · "}
                    <span style={{color:"var(--accent)",fontWeight:600}}>+{weightPreview.gain}</span>{" / "}
                    <span style={{color:"var(--danger)",fontWeight:600}}>−{weightPreview.lose}</span>
                    {weightPreview.person_kept > 0 && <span style={{color:"var(--muted)"}}> · {weightPreview.person_kept} person-set kept</span>}
                  </div>
                  {weightPreview.needs_rescore > 0 && (
                    <div style={{...hint,marginTop:4}}>
                      <b>Needs a full rescore:</b> {weightPreview.needs_rescore} video{weightPreview.needs_rescore !== 1 ? "s" : ""} processed before raw scores were kept (4.6.0). They keep their scores until you run one from the <b>Scoring</b> tab ({rescoreLine({...weightPreview.rescore, videos: weightPreview.needs_rescore, estimated_seconds: weightPreview.rescore.seconds_per_video * weightPreview.needs_rescore})}).
                    </div>
                  )}
                </>
              )}
            </div>
          )}
          <div style={{...hint,marginTop:8}}>
            {weightNote && !weightMoved
              ? <>Applied. {weightNote.instant} video{weightNote.instant !== 1 ? "s" : ""} re-scored from raw scores; newly processed videos use it too.{weightNote.needs_rescore > 0 && <> {weightNote.needs_rescore} older video{weightNote.needs_rescore !== 1 ? "s" : ""} change only with a full rescore.</>}</>
              : <>Multiplies the AI's raw score before the threshold. Videos processed since 4.6.0 keep their raw scores, so they re-score instantly. Older videos need a full rescore.</>}
          </div>
        </div>

        <div style={section}>
          <div style={{display:"flex",alignItems:"baseline",gap:8,marginBottom:6}}>
            <div style={head}>Learning</div>
            {learning?.model?.status === "active" && <span className="chip chip-green">{Math.round(learning.model.share * 100)}% learned</span>}
          </div>
          <LearningDetail data={learning} hint={hint} />
        </div>

        <div style={{...section, flex:"1 1 100%"}}>
          <div style={{display:"flex",alignItems:"baseline",gap:8,marginBottom:6}}>
            <div style={head}>Prompts</div>
            {prompts?.customized && <span className="chip chip-orange">edited</span>}
            <span style={hint}>Phrases CLIP compares each frame against. Edits apply to newly processed videos at once; existing videos change only with a rescore.</span>
          </div>
          {!prompts ? <div style={hint}>Loading…</div> : (
            <>
              {draft.map((p, i) => (
                <div key={i} style={{display:"flex",gap:6,marginBottom:6}}>
                  <input className="field" value={p} maxLength={prompts.max_length} placeholder="e.g. a person wearing a red hat"
                         onChange={e => setDraft(d => d.map((x, j) => j === i ? e.target.value : x))} style={{flex:1,maxWidth:460}} />
                  <button className="btn btn-secondary btn-sm" title="Remove" disabled={draft.length === 1} onClick={() => setDraft(d => d.filter((_, j) => j !== i))}>✕</button>
                </div>
              ))}
              <div style={{display:"flex",gap:8,flexWrap:"wrap",alignItems:"center",marginTop:4}}>
                <button className="btn btn-secondary btn-sm" disabled={draft.length >= prompts.max_prompts} onClick={() => setDraft(d => [...d, ""])}>+ Phrase</button>
                <button className="btn btn-secondary btn-sm" disabled={!cleanDraft.length || busy === "estimate"} onClick={estimatePrompts}>{busy === "estimate" ? "Estimating…" : "Estimate effect"}</button>
                <button className="btn btn-primary btn-sm" disabled={!cleanDraft.length || !draftChanged || busy === "prompts"} onClick={savePrompts}>Save prompts</button>
                {(prompts.customized) && <button className="btn btn-secondary btn-sm" disabled={busy === "prompts"} onClick={restorePrompts}>{prompts.defaults.length ? "Restore defaults" : "Remove prompts"}</button>}
              </div>
              {estimate && (
                <div style={{fontSize:13,marginTop:8,fontVariantNumeric:"tabular-nums"}}>
                  <span className="chip chip-muted">approximate</span>{" "}
                  Of {estimate.videos_estimated} videos: {estimate.with_old} → {estimate.with_new} would carry the tag
                  (<span style={{color:"var(--accent)"}}>+{estimate.gain}</span> / <span style={{color:"var(--danger)"}}>−{estimate.lose}</span>
                  {estimate.person_kept > 0 && <>, {estimate.person_kept} person-set kept</>}) at threshold {estimate.threshold}.
                  <div style={{...hint,marginTop:4}}>
                    Scored once per video from its stored average frame, without the per-frame average or YOLO adjustments the real tagging uses. A rescore gives the exact effect.
                    {estimate.without_embedding > 0 && ` ${estimate.without_embedding} videos have no stored embedding and aren't counted.`}
                  </div>
                </div>
              )}
              {prompts.custom && (row.threshold ?? 0) >= 0.9 && (
                <div style={{...hint,marginTop:8,color:"var(--warning)"}}>
                  This custom tag's threshold is {row.threshold}, so the AI will score it but almost never assign it. Lower the threshold above (around 0.25–0.35 is typical) so newly processed videos can get it.
                </div>
              )}
            </>
          )}
        </div>
      </div>
    );
  }

  // Library-wide scoring settings and the full rescore (replaces the old Scoring screen, CAP-13).
  function StudioScoringTab({ overview, onToast, onChanged }) {
    const [nudenet, setNudenet] = useState(overview?.nudenet_threshold ?? 0.5);
    const [est, setEst] = useState(null);
    const [confirm, setConfirm] = useState(false);
    async function loadEstimate() {
      try { setEst(await api("/api/admin/tag-studio/rescore")); } catch (e) { onToast(e.message, "error"); }
    }
    useEffect(() => { loadEstimate(); }, []);
    useEffect(() => { setNudenet(overview?.nudenet_threshold ?? 0.5); }, [overview?.nudenet_threshold]);
    async function saveNudenet() {
      try { await api("/api/admin/scoring", { method: "POST", body: JSON.stringify({ nudenet_threshold: Number(nudenet) }) }); onToast("NudeNet threshold saved"); onChanged(); }
      catch (e) { onToast(e.message, "error"); }
    }
    async function startRescore() {
      setConfirm(false);
      try { await api("/api/admin/reprocess-all", { method: "POST" }); onToast("Full rescore started. Follow it on the Jobs page."); loadEstimate(); onChanged(); }
      catch (e) { onToast(e.message, "error"); }
    }
    const hint = { fontSize:12, color:"var(--muted)", lineHeight:1.6 };
    return (
      <div style={{maxWidth:680,display:"grid",gap:16}}>
        {confirm && est && <ConfirmModal message={`Rescore all ${est.videos} videos? It re-reads frames for every video and takes about ${fmtEta(est.estimated_seconds)}. Videos whose tags a person set keep them.`}
                                         onConfirm={startRescore} onCancel={() => setConfirm(false)} confirmLabel="Start rescore" confirmClass="btn-warning" />}
        <div style={{background:"var(--panel-2)",borderRadius:"var(--radius)",padding:14}}>
          <div style={{fontWeight:600,marginBottom:6}}>Full rescore</div>
          <div style={hint}>
            Re-reads frames and rescores every video with the current prompts and weights, and stores raw scores so later weight changes apply instantly. Needed after a prompt change, and for a weight change to reach videos processed before 4.6.0. A threshold change never needs it. The rescore uses prompt scores only: learning changes existing videos only through reviewed proposals.
            {est && <><br />{rescoreLine(est)}.</>}
          </div>
          <div style={{display:"flex",gap:8,marginTop:10,alignItems:"center"}}>
            <button className="btn btn-warning btn-sm" disabled={!est || est.running} onClick={() => setConfirm(true)}>{est?.running ? "Rescore running…" : "Start full rescore"}</button>
            <a href="#/jobs" style={{fontSize:12}}>Open Jobs</a>
          </div>
        </div>
        <div style={{background:"var(--panel-2)",borderRadius:"var(--radius)",padding:14}}>
          <div style={{fontWeight:600,marginBottom:6}}>NudeNet threshold</div>
          <div style={hint}>Minimum confidence for a NudeNet detection to count in a video's AI signals (0.1–0.95). Applies to newly processed videos.</div>
          <div style={{display:"flex",gap:8,marginTop:10,alignItems:"center"}}>
            <input className="field" type="number" step="0.01" min={0.1} max={0.95} value={nudenet} onChange={e => setNudenet(e.target.value)} style={{width:100}} />
            <button className="btn btn-primary btn-sm" disabled={Number(nudenet) === Number(overview?.nudenet_threshold)} onClick={saveNudenet}>Save</button>
          </div>
        </div>
        <div style={hint}>Per-tag thresholds, weights and prompts are on the <b>Tags</b> tab: click a tag to tune it.</div>
      </div>
    );
  }

  // Learning from people's tag decisions (phase 3: CAP-5, CAP-6).
  function StudioLearningTab({ onToast, onChanged, onOpenTag }) {
    const [data, setData] = useState(null);
    const [bulk, setBulk] = useState(0.6);
    const [busy, setBusy] = useState("");
    async function load() {
      try { const r = await api("/api/admin/tag-studio/learning"); setData(r); setBulk(r.bulk_weight); }
      catch (e) { onToast(e.message, "error"); }
    }
    useEffect(() => { load(); }, []);
    async function retrain() {
      setBusy("retrain");
      try {
        const r = await api("/api/admin/tag-studio/learning/retrain", { method: "POST" });
        setData(r); onChanged();
        onToast(`Model v${r.retrained.version} trained: ${r.retrained.active.length} tag${r.retrained.active.length !== 1 ? "s" : ""} now use learning, ${r.retrained.proposals} proposed change${r.retrained.proposals !== 1 ? "s" : ""} to review`);
      } catch (e) { onToast(e.message, "error"); }
      setBusy("");
    }
    async function saveBulk() {
      setBusy("bulk");
      try { const r = await api("/api/admin/tag-studio/learning/settings", { method: "POST", body: JSON.stringify({ bulk_weight: Number(bulk) }) }); setData(r); onToast("Bulk weight saved. It counts from the next retrain."); }
      catch (e) { onToast(e.message, "error"); }
      setBusy("");
    }
    const hint = { fontSize:12, color:"var(--muted)", lineHeight:1.6 };
    if (!data) return <div style={hint}>Loading…</div>;
    const rows = Object.values(data.tags).filter(r => r.learnable)
      .sort((a, b) => ((b.model?.share || 0) - (a.model?.share || 0)) || ((b.current_evidence.positive + b.current_evidence.negative) - (a.current_evidence.positive + a.current_evidence.negative)));
    const statusChip = m => !m ? <span className="chip chip-muted">not trained</span>
      : m.status === "active" ? <span className="chip chip-green">{Math.round(m.share * 100)}% learned</span>
      : m.status === "needs_evidence" ? <span className="chip chip-muted">needs decisions</span>
      : <span className="chip chip-orange">{m.status === "no_gain" ? "no gain yet" : "too few held out"}</span>;
    return (
      <div style={{display:"grid",gap:16}}>
        <div style={{display:"flex",gap:16,flexWrap:"wrap"}}>
          <div style={{background:"var(--panel-2)",borderRadius:"var(--radius)",padding:14,flex:"1 1 340px"}}>
            <div style={{fontWeight:600,marginBottom:6}}>Retrain</div>
            <div style={hint}>
              Trains a small model per tag on what people decided: tags they added, kept or removed, one by one or in bulk. The AI's own decisions are never used. Reads only stored data and takes seconds.
              A tag's model gets a share of the score only when it beats the prompts on held-out decisions. The share is used for newly downloaded videos. Existing videos change only when a person approves a proposal in Review Studio.
              <br />{data.model_version ? <>Current model v{data.model_version}, trained {String(data.trained_at).replace("T", " ").slice(0, 16)}.</> : "No model trained yet."}
              {" "}{data.raw_scores} of {data.videos} videos have raw scores.
              {data.pending_proposals > 0 && <>{" "}<a href="#/admin/review">{data.pending_proposals} proposed change{data.pending_proposals !== 1 ? "s" : ""} waiting in Review Studio →</a></>}
            </div>
            <div style={{marginTop:10}}><button className="btn btn-primary btn-sm" disabled={busy === "retrain" || data.running} onClick={retrain}>{busy === "retrain" ? "Training…" : "Retrain now"}</button></div>
          </div>
          <div style={{background:"var(--panel-2)",borderRadius:"var(--radius)",padding:14,flex:"1 1 260px"}}>
            <div style={{fontWeight:600,marginBottom:6}}>Bulk decisions count as</div>
            <div style={hint}>How much one decision made in a batch (Review Studio batch actions) counts against one made video by video. {data.bulk_weight_range[0]}–{data.bulk_weight_range[1]}.</div>
            <div style={{display:"flex",gap:8,marginTop:10,alignItems:"center"}}>
              <input className="field" type="number" step="0.01" min={data.bulk_weight_range[0]} max={data.bulk_weight_range[1]} value={bulk} onChange={e => setBulk(e.target.value)} style={{width:90}} />
              <button className="btn btn-primary btn-sm" disabled={busy === "bulk" || Number(bulk) === Number(data.bulk_weight)} onClick={saveBulk}>Save</button>
            </div>
          </div>
        </div>
        <div style={{overflowX:"auto"}}>
          <table className="stbl">
            <thead><tr><th>Tag</th><th>Status</th><th>Has it</th><th>Doesn't</th><th>In bulk</th><th>Held-out agreement</th></tr></thead>
            <tbody>
              {rows.map(r => {
                const m = r.model, ev = r.current_evidence;
                return (
                  <tr key={r.tag} style={{cursor:"pointer"}} onClick={() => onOpenTag(r.tag)}>
                    <td style={{fontWeight:600}}>{r.tag}</td>
                    <td>{statusChip(m)}</td>
                    <td style={{fontVariantNumeric:"tabular-nums"}}>{ev.positive}<span style={{color:"var(--muted)"}}> / {data.min_positive}</span></td>
                    <td style={{fontVariantNumeric:"tabular-nums"}}>{ev.negative}<span style={{color:"var(--muted)"}}> / {data.min_negative}</span></td>
                    <td style={{fontVariantNumeric:"tabular-nums"}}>{ev.bulk_positive + ev.bulk_negative}</td>
                    <td style={{fontVariantNumeric:"tabular-nums"}}>{m && m.held_out > 0 ? <>{pctOrDash(m.agreement.prompt)} → <b>{pctOrDash(m.agreement.blended)}</b> <span style={{color:"var(--muted)"}}>({m.held_out})</span></> : "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {rows.length === 0 && <div style={hint}>No AI-scored tags yet.</div>}
        </div>
        <div style={hint}>Counts are people's decisions on videos now; a model needs {data.min_positive} of each, with a stored embedding. Click a tag to see its details.</div>
      </div>
    );
  }

  function TagStudioDrilldown({ row, histMax, onToast, onClose, onChanged }) {
    const [sort, setSort] = useState("score");
    const [show, setShow] = useState("all");
    const [data, setData] = useState(null);
    const [items, setItems] = useState([]);
    const PAGE = 48;
    async function load(offset = 0) {
      try {
        const r = await api(`/api/admin/tag-studio/tags/${encodeURIComponent(row.tag)}/videos?sort=${sort}&show=${show}&limit=${PAGE}&offset=${offset}`);
        setData(r);
        setItems(prev => offset ? [...prev, ...(r.items || [])] : (r.items || []));
      } catch (e) { onToast(e.message, "error"); }
    }
    useEffect(() => { setItems([]); load(0); }, [row.tag, sort, show]);
    return (
      <div style={{background:"var(--panel-2)",borderRadius:"var(--radius)",padding:14,margin:"6px 0 14px"}}>
        <TagTuner row={row} histMax={histMax} onToast={onToast} onChanged={() => { onChanged && onChanged(); load(0); }} />
        <div style={{display:"flex",alignItems:"center",gap:8,flexWrap:"wrap",marginBottom:10}}>
          <div style={{fontWeight:700}}>{row.label}</div>
          <div style={{fontSize:12,color:"var(--muted)"}}>{data ? `${data.total} video${data.total !== 1 ? "s" : ""}` : "Loading…"} · threshold {row.threshold ?? "—"}</div>
          <div style={{flex:1}} />
          <select className="select" value={show} onChange={e => setShow(e.target.value)} style={{height:30}}>
            <option value="all">All scored videos</option><option value="tagged">Has this tag</option><option value="untagged">Doesn't have it</option>
          </select>
          <select className="select" value={sort} onChange={e => setSort(e.target.value)} style={{height:30}}>
            <option value="score">Highest confidence first</option><option value="threshold">Closest to threshold first</option>
          </select>
          <button className="btn btn-secondary btn-sm" onClick={onClose}>Close</button>
        </div>
        {items.length === 0 && data && <div style={{color:"var(--muted)",fontSize:13}}>No videos match.</div>}
        <div style={{display:"grid",gridTemplateColumns:"repeat(auto-fill,minmax(150px,1fr))",gap:10}}>
          {items.map(it => (
            <a key={it.path} href={"#/item/" + encodeURIComponent(it.path)} title={it.path}
               style={{display:"block",borderRadius:"var(--radius)",overflow:"hidden",background:"var(--panel)",color:"inherit",textDecoration:"none",outline:it.has_tag ? "2px solid var(--accent)" : "none"}}>
              <img src={it.thumb_url} alt="" loading="lazy" onError={e => { e.currentTarget.style.visibility = "hidden"; }}
                   style={{width:"100%",aspectRatio:"16/9",objectFit:"cover",display:"block",background:"#0a0e14"}} />
              <div style={{padding:"5px 7px",fontSize:11}}>
                <div style={{overflow:"hidden",textOverflow:"ellipsis",whiteSpace:"nowrap"}}>{it.filename}</div>
                <div style={{display:"flex",justifyContent:"space-between",color:"var(--muted)",marginTop:2}}>
                  <span>{it.score != null ? it.score.toFixed(3) : "no score"}</span>
                  <span title={it.decided_by === "person" ? "A person set this video's tags" : "Tags decided by the AI"}>{it.has_tag ? "✓ " : ""}{it.decided_by === "person" ? "👤" : "🤖"}</span>
                </div>
              </div>
            </a>
          ))}
        </div>
        {data && items.length < data.total && (
          <button className="btn btn-secondary btn-sm" style={{marginTop:10}} onClick={() => load(items.length)}>Load more ({data.total - items.length} left)</button>
        )}
      </div>
    );
  }

  function TagMetaEditor({ row, onSaved, onCancel, onToast }) {
    const [form, setForm] = useState({ label: row.label, group: row.group, color: row.color || "", hidden: row.hidden, locked: row.locked });
    async function save() {
      try {
        await api("/api/tags/metadata", { method: "POST", body: JSON.stringify({ metadata: { [row.tag]: form } }) });
        onToast("Tag updated"); onSaved();
      } catch (e) { onToast(e.message, "error"); }
    }
    return (
      <div style={{display:"flex",gap:8,flexWrap:"wrap",alignItems:"center",background:"var(--panel-2)",borderRadius:"var(--radius)",padding:10,margin:"6px 0 12px"}}>
        <input className="field" value={form.label} onChange={e => setForm(f => ({...f, label: e.target.value}))} placeholder="Label" style={{width:160}} />
        <input className="field" value={form.group} onChange={e => setForm(f => ({...f, group: e.target.value}))} placeholder="Group" style={{width:130}} />
        <input type="color" value={form.color || "#6b7280"} onChange={e => setForm(f => ({...f, color: e.target.value}))} title="Color" style={{width:38,height:34,border:"none",background:"none"}} />
        <label style={{fontSize:13}}><input type="checkbox" checked={form.hidden} onChange={e => setForm(f => ({...f, hidden: e.target.checked}))} /> Hidden</label>
        <label style={{fontSize:13}}><input type="checkbox" checked={form.locked} onChange={e => setForm(f => ({...f, locked: e.target.checked}))} /> Locked</label>
        <button className="btn btn-primary btn-sm" onClick={save}>Save</button>
        <button className="btn btn-secondary btn-sm" onClick={onCancel}>Cancel</button>
      </div>
    );
  }

  function MappingsEditor({ onToast }) {
    const [groups, setGroups] = useState(null);  // [{name, rows:[{value, label}]}]
    const [saving, setSaving] = useState(false);
    async function load() {
      try {
        const r = await api("/api/tags/mappings");
        setGroups(Object.entries(r.mappings || {}).map(([name, map]) => ({
          name, rows: Object.entries(map || {}).map(([value, label]) => ({ value, label: String(label ?? "") })),
        })));
      } catch (e) { onToast(e.message, "error"); }
    }
    useEffect(() => { load(); }, []);
    if (!groups) return <div style={{color:"var(--muted)"}}>Loading…</div>;
    const problems = [];
    groups.forEach(g => {
      const seen = new Set();
      g.rows.forEach(r => {
        const v = r.value.trim();
        if (!v) problems.push(`${g.name}: a row has no signal value`);
        else if (seen.has(v)) problems.push(`${g.name}: "${v}" appears twice`);
        if (!r.label.trim()) problems.push(`${g.name}: "${v || "?"}" has no display tag`);
        seen.add(v);
      });
    });
    const update = (gi, ri, patch) => setGroups(gs => gs.map((g, i) => i !== gi ? g : { ...g, rows: g.rows.map((r, j) => j !== ri ? r : { ...r, ...patch }) }));
    async function save() {
      if (problems.length) return;
      setSaving(true);
      try {
        const mappings = Object.fromEntries(groups.map(g => [g.name, Object.fromEntries(g.rows.map(r => [r.value.trim(), r.label.trim()]))]));
        await api("/api/tags/mappings", { method: "POST", body: JSON.stringify({ mappings }) });
        onToast("Display mappings saved"); load();
      } catch (e) { onToast(e.message, "error"); }
      setSaving(false);
    }
    return (
      <div>
        <div style={{fontSize:12,color:"var(--muted)",marginBottom:12}}>
          Which display tag each NudeNet signal value shows as on library cards. Changes apply the next time the library loads.
        </div>
        {groups.map((g, gi) => (
          <div key={g.name} style={{marginBottom:16}}>
            <div style={{fontWeight:600,fontSize:13,marginBottom:6}}><code>{g.name}</code></div>
            {g.rows.map((r, ri) => (
              <div key={ri} style={{display:"flex",gap:8,marginBottom:6,alignItems:"center"}}>
                <input className="field" value={r.value} onChange={e => update(gi, ri, { value: e.target.value })} placeholder="signal value" style={{width:180,fontFamily:"monospace",fontSize:12}} />
                <span style={{color:"var(--muted)"}}>→</span>
                <input className="field" value={r.label} onChange={e => update(gi, ri, { label: e.target.value })} placeholder="display tag" style={{width:200}} />
                <button className="btn btn-secondary btn-sm" title="Remove" onClick={() => setGroups(gs => gs.map((x, i) => i !== gi ? x : { ...x, rows: x.rows.filter((_, j) => j !== ri) }))}>✕</button>
              </div>
            ))}
            <button className="btn btn-secondary btn-sm" onClick={() => setGroups(gs => gs.map((x, i) => i !== gi ? x : { ...x, rows: [...x.rows, { value: "", label: "" }] }))}>+ Add value</button>
          </div>
        ))}
        {problems.length > 0 && <div style={{color:"var(--danger)",fontSize:12,marginBottom:8}}>Fix before saving: {problems.slice(0, 4).join("; ")}{problems.length > 4 ? "…" : ""}</div>}
        <div style={{display:"flex",gap:8}}>
          <button className="btn btn-primary btn-sm" onClick={save} disabled={saving || problems.length > 0}>{saving ? "Saving…" : "Save mappings"}</button>
          <button className="btn btn-secondary btn-sm" onClick={load} disabled={saving}>Discard changes</button>
        </div>
      </div>
    );
  }

  function AdminTagManagement({ onToast, initialTab = "tags" }) {
    const [overview, setOverview] = useState(null);
    const [tab, setTab] = useState(initialTab);
    const [filter, setFilter] = useState("");
    const [openTag, setOpenTag] = useState(null);
    const [editTag, setEditTag] = useState(null);
    const [deleteRow, setDeleteRow] = useState(null);
    const [newTag, setNewTag] = useState({ name: "", group: "Custom" });
    const [suggestions, setSuggestions] = useState([]);
    const [mergeTarget, setMergeTarget] = useState({});
    const [migration, setMigration] = useState(null);
    const [migrateConfirm, setMigrateConfirm] = useState(false);
    const [migrating, setMigrating] = useState(false);

    async function loadOverview() {
      try { setOverview(await api("/api/admin/tag-studio/overview")); } catch (e) { onToast(e.message, "error"); }
    }
    async function loadSuggestions() {
      try { const r = await api("/api/tags/suggestions"); setSuggestions(r.suggestions || []); } catch (e) { onToast(e.message, "error"); }
    }
    async function loadMigration() {
      try { setMigration(await api("/api/admin/tag-studio/migration")); } catch (e) { onToast(e.message, "error"); }
    }
    useEffect(() => { loadOverview(); loadSuggestions(); loadMigration(); }, []);

    async function createTag() {
      const name = newTag.name.trim();
      if (!name) return;
      try {
        await api("/api/tags", { method: "POST", body: JSON.stringify({ tag: name, group: newTag.group.trim() || "Custom" }) });
        onToast(`Created ${name}`); setNewTag({ name: "", group: newTag.group }); loadOverview();
      } catch (e) { onToast(e.message, "error"); }
    }
    async function deleteTag() {
      const row = deleteRow; setDeleteRow(null);
      try {
        const r = await api(`/api/tags/${encodeURIComponent(row.tag)}`, { method: "DELETE" });
        onToast(`Deleted ${row.tag}${r.removed_from ? ` and removed it from ${r.removed_from} video${r.removed_from !== 1 ? "s" : ""}` : ""}`);
        if (openTag === row.tag) setOpenTag(null);
        loadOverview();
      } catch (e) { onToast(e.message, "error"); }
    }
    async function approve(s, mergeInto) {
      try {
        const r = await api(`/api/tags/suggestions/${s.id}/approve`, { method: "POST", body: JSON.stringify(mergeInto ? { merge_into: mergeInto } : {}) });
        onToast(mergeInto ? `Merged into ${r.tag}` : `Added ${r.tag}`); loadSuggestions(); loadOverview();
      } catch (e) { onToast(e.message, "error"); }
    }
    async function reject(s) {
      try { await api(`/api/tags/suggestions/${s.id}/reject`, { method: "POST" }); onToast("Rejected"); loadSuggestions(); loadOverview(); }
      catch (e) { onToast(e.message, "error"); }
    }
    async function runMigration() {
      setMigrateConfirm(false); setMigrating(true);
      try {
        const r = await api("/api/tags/migrate-labels", { method: "POST", body: JSON.stringify({ label_source: "ai_inferred" }) });
        onToast(`Labelled ${r.labels_written} tag${r.labels_written !== 1 ? "s" : ""} on ${r.paths_processed} videos`);
        loadMigration(); loadOverview();
      } catch (e) { onToast(e.message, "error"); }
      setMigrating(false);
    }

    const rows = (overview?.tags || []).filter(r => !filter || `${r.tag} ${r.label} ${r.group}`.toLowerCase().includes(filter.toLowerCase()));
    const histMax = overview?.histogram?.max ?? 1.5;
    const vocabulary = (overview?.tags || []).map(r => r.tag);
    const pending = overview?.pending_suggestions ?? suggestions.length;
    const tabBtn = (id, label) => (
      <button key={id} className={`btn btn-sm ${tab === id ? "btn-primary" : "btn-secondary"}`} onClick={() => setTab(id)}>{label}</button>
    );

    return (
      <div style={{padding:24}}>
        {migrateConfirm && <ConfirmModal message={`Label ${migration?.unlabeled_tags ?? 0} legacy tag assignments as AI-decided so corrections to them can teach the AI?`} onConfirm={runMigration} onCancel={() => setMigrateConfirm(false)} confirmLabel="Prepare" confirmClass="btn-primary" />}
        {deleteRow && <ConfirmModal message={deleteRow.videos.total > 0 ? `Delete "${deleteRow.tag}" and remove it from ${deleteRow.videos.total} video${deleteRow.videos.total !== 1 ? "s" : ""} (including ${deleteRow.videos.person} with tags a person set)? This can't be undone.` : `Delete "${deleteRow.tag}"? No videos have it.`}
                                    onConfirm={deleteTag} onCancel={() => setDeleteRow(null)} confirmLabel="Delete" confirmClass="btn-danger" />}
        <div style={{display:"flex",alignItems:"baseline",gap:12,flexWrap:"wrap",marginBottom:4}}>
          <div style={{fontWeight:700,fontSize:18}}>🧠 AI Tag Studio</div>
          {overview && <div style={{fontSize:12,color:"var(--muted)"}}>{overview.tags.length} tags · {overview.videos} videos</div>}
        </div>
        <div style={{fontSize:12,color:"var(--muted)",marginBottom:16}}>How the AI tags your library, and how people's corrections are shaping it.</div>
        <div style={{display:"flex",gap:8,marginBottom:16,flexWrap:"wrap"}}>
          {tabBtn("tags", "Tags")}
          {tabBtn("suggestions", <>Suggestions {pending > 0 && <span className="chip chip-orange" style={{marginLeft:4}}>{pending}</span>}</>)}
          {tabBtn("learning", <>Learning {overview?.model_version > 0 && <span className="chip chip-muted" style={{marginLeft:4}}>v{overview.model_version}</span>}</>)}
          {tabBtn("scoring", <>Scoring {overview?.rescore_running && <span className="chip chip-orange" style={{marginLeft:4}}>rescoring</span>}</>)}
          {tabBtn("mappings", "Display mappings")}
          {migration && migration.unlabeled_tags > 0 && tabBtn("prepare", <>Prepare for learning <span className="chip chip-orange" style={{marginLeft:4}}>{migration.unlabeled_tags}</span></>)}
        </div>

        {tab === "tags" && (
          !overview ? <div style={{color:"var(--muted)"}}>Loading…</div> : (
          <div>
            <div style={{display:"flex",gap:8,marginBottom:12,flexWrap:"wrap",alignItems:"center"}}>
              <input className="field" value={filter} onChange={e => setFilter(e.target.value)} placeholder="Filter tags…" style={{width:200}} />
              <div style={{flex:1}} />
              <input className="field" value={newTag.name} onChange={e => setNewTag(t => ({...t, name: e.target.value}))} onKeyDown={e => e.key === "Enter" && createTag()} placeholder="New tag name" style={{width:160}} />
              <input className="field" value={newTag.group} onChange={e => setNewTag(t => ({...t, group: e.target.value}))} placeholder="Group" style={{width:110}} />
              <button className="btn btn-primary btn-sm" onClick={createTag} disabled={!newTag.name.trim()}>+ Add tag</button>
            </div>
            <div style={{overflowX:"auto"}}>
              <table style={{width:"100%",fontSize:13,borderCollapse:"collapse",minWidth:820}}>
                <thead>
                  <tr style={{color:"var(--muted)",textAlign:"left",fontSize:11,textTransform:"uppercase",letterSpacing:".04em"}}>
                    <th style={{padding:"6px 8px"}}>Tag</th>
                    <th title="Videos with this tag: decided by the AI vs. set by a person">Videos (🤖 / 👤)</th>
                    <th title="How confident the AI was across all scored videos. Dashed line: threshold; highlighted bars are above it.">Confidence</th>
                    <th>Threshold</th><th>Weight</th>
                    <th title="Nudge from people's recent edits, applied when a video is tagged (±0.08 max)">Edit nudge</th>
                    <th title="Training labels from people: one-by-one / in bulk">People's labels</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map(r => {
                    const person = PERSON_LABELS.reduce((n, k) => n + (r.labels[k] || 0), 0);
                    const bulk = (r.labels.bulk_added || 0) + (r.labels.bulk_confirmed || 0) + (r.labels.bulk_corrected || 0);
                    const total = r.videos.total || 0;
                    return (
                      <React.Fragment key={r.tag}>
                        <tr style={{borderTop:"1px solid var(--border)",cursor:"pointer",background:openTag === r.tag ? "var(--panel-2)" : undefined}}
                            onClick={() => setOpenTag(openTag === r.tag ? null : r.tag)}>
                          <td style={{padding:"8px"}}>
                            <div style={{display:"flex",alignItems:"center",gap:6,flexWrap:"wrap"}}>
                              <span style={{width:9,height:9,borderRadius:"50%",background:r.color || "var(--muted)",flexShrink:0}} />
                              <span style={{fontWeight:600,opacity:r.hidden ? 0.55 : 1}}>{r.label}</span>
                              {r.label !== r.tag && <span style={{fontSize:11,color:"var(--muted)"}}>({r.tag})</span>}
                              <span className="chip chip-muted">{r.group}</span>
                              {r.hidden && <span className="chip chip-muted">hidden</span>}
                              {r.locked && <span className="chip chip-muted">🔒</span>}
                              {!r.ai_scored && <span className="chip chip-orange" title="This tag has no CLIP prompts, so the AI never assigns it. Only people can.">manual only</span>}
                              {r.learning?.status === "active" && <span className="chip chip-green" title={`Learned from people's decisions: ${Math.round(r.learning.share * 100)}% of the score for newly downloaded videos`}>{Math.round(r.learning.share * 100)}% learned</span>}
                            </div>
                          </td>
                          <td style={{minWidth:120}}>
                            <div style={{fontVariantNumeric:"tabular-nums"}}>{total} <span style={{color:"var(--muted)",fontSize:12}}>({r.videos.ai} / {r.videos.person})</span></div>
                            {total > 0 && (
                              <div style={{display:"flex",height:4,borderRadius:2,overflow:"hidden",marginTop:3,width:100,background:"var(--border)"}}>
                                <div style={{width:`${r.videos.ai / total * 100}%`,background:"var(--accent)"}} />
                                <div style={{width:`${r.videos.person / total * 100}%`,background:"var(--warning)"}} />
                              </div>
                            )}
                          </td>
                          <td>{r.scores.count > 0
                            ? <div title={`${r.scores.count} scored · mean ${r.scores.mean}`}><ScoreHistogram hist={r.scores.histogram} max={histMax} threshold={r.threshold} /></div>
                            : <span style={{color:"var(--muted)",fontSize:12}}>no scores</span>}</td>
                          <td style={{fontVariantNumeric:"tabular-nums"}}>{r.threshold ?? "—"}</td>
                          <td style={{fontVariantNumeric:"tabular-nums"}}>{r.weight ?? "—"}</td>
                          <td style={{fontVariantNumeric:"tabular-nums",color:r.feedback_bias > 0 ? "var(--accent)" : r.feedback_bias < 0 ? "var(--danger)" : "var(--muted)"}}>
                            {r.feedback_bias > 0 ? "+" : ""}{r.feedback_bias.toFixed(2)}
                          </td>
                          <td style={{fontVariantNumeric:"tabular-nums"}}>{person}{bulk > 0 && <span style={{color:"var(--muted)",fontSize:12}}> ({person - bulk} / {bulk} bulk)</span>}</td>
                          <td style={{whiteSpace:"nowrap"}} onClick={e => e.stopPropagation()}>
                            <button className="btn btn-secondary btn-sm" onClick={() => setEditTag(editTag === r.tag ? null : r.tag)} title="Edit label, group, color">✎</button>
                            {r.custom && <button className="btn btn-danger btn-sm" style={{marginLeft:4}} onClick={() => setDeleteRow(r)} title="Delete this custom tag">🗑</button>}
                          </td>
                        </tr>
                        {editTag === r.tag && (
                          <tr><td colSpan={8}><TagMetaEditor row={r} onToast={onToast} onCancel={() => setEditTag(null)} onSaved={() => { setEditTag(null); loadOverview(); }} /></td></tr>
                        )}
                        {openTag === r.tag && (
                          <tr><td colSpan={8}><TagStudioDrilldown row={r} histMax={histMax} onToast={onToast} onClose={() => setOpenTag(null)} onChanged={loadOverview} /></td></tr>
                        )}
                      </React.Fragment>
                    );
                  })}
                </tbody>
              </table>
              {rows.length === 0 && <div style={{color:"var(--muted)",padding:12}}>No tags match "{filter}".</div>}
            </div>
            <div style={{fontSize:11,color:"var(--muted)",marginTop:10}}>
              Click a tag to tune its threshold, weight and prompts, see what it learned and see its videos. Retrain on the <b>Learning</b> tab.
            </div>
          </div>
          )
        )}

        {tab === "suggestions" && (
          suggestions.length === 0 ? (
            <div className="empty"><div className="empty-icon">✓</div><div className="empty-title">No pending suggestions</div></div>
          ) : suggestions.map(s => (
            <div key={s.id} className="suggestion-row">
              {s.thumb_url && (
                <a href={"#/item/" + encodeURIComponent(s.video_path)} title="Open the video" style={{flexShrink:0}}>
                  <img src={s.thumb_url} alt="" onError={e => { e.currentTarget.style.visibility = "hidden"; }}
                       style={{width:96,aspectRatio:"16/9",objectFit:"cover",borderRadius:6,display:"block",background:"#0a0e14"}} />
                </a>
              )}
              <div style={{flex:1,minWidth:160}}>
                <div style={{fontWeight:600}}>{s.tag}</div>
                <div style={{fontSize:12,color:"var(--muted)"}}>Suggested by {s.suggested_by || "user"}{!s.video_exists && s.video_path ? " · video no longer in library" : ""}</div>
              </div>
              <button className="btn btn-primary btn-sm" onClick={() => approve(s)}>Add as new tag</button>
              <select className="select" value={mergeTarget[s.id] || ""} onChange={e => setMergeTarget(m => ({...m, [s.id]: e.target.value}))} style={{height:30,maxWidth:180}}>
                <option value="">Merge into…</option>
                {vocabulary.map(t => <option key={t} value={t}>{t}</option>)}
              </select>
              <button className="btn btn-secondary btn-sm" disabled={!mergeTarget[s.id]} onClick={() => approve(s, mergeTarget[s.id])}>Merge</button>
              <button className="btn btn-danger btn-sm" onClick={() => reject(s)}>Reject</button>
            </div>
          ))
        )}

        {tab === "learning" && <StudioLearningTab onToast={onToast} onChanged={loadOverview} onOpenTag={t => { setFilter(""); setOpenTag(t); setTab("tags"); }} />}

        {tab === "scoring" && <StudioScoringTab overview={overview} onToast={onToast} onChanged={loadOverview} />}

        {tab === "mappings" && <MappingsEditor onToast={onToast} />}

        {tab === "prepare" && migration && (
          <div style={{maxWidth:620}}>
            <div style={{fontWeight:600,marginBottom:8}}>Prepare your library for learning</div>
            <div style={{fontSize:13,color:"var(--muted)",marginBottom:12,lineHeight:1.6}}>
              {migration.unlabeled_tags} tag assignment{migration.unlabeled_tags !== 1 ? "s" : ""} on {migration.videos} video{migration.videos !== 1 ? "s" : ""} predate
              training labels (from before 4.5.0). When someone removes one of those tags, nothing records that the AI was wrong.
              This one-time step marks them as AI-decided, so corrections to them teach the AI like any other.
            </div>
            <button className="btn btn-primary btn-sm" onClick={() => setMigrateConfirm(true)} disabled={migrating}>
              {migrating ? "Working…" : `Prepare ${migration.unlabeled_tags} legacy tag${migration.unlabeled_tags !== 1 ? "s" : ""}`}
            </button>
          </div>
        )}
      </div>
    );
  }

  /* ─────────── AdminUsers ─────────── */
  function AdminUsers({ onToast }) {
    const [users, setUsers] = useState([]);
    const [loading, setLoading] = useState(true);
    const [creating, setCreating] = useState(false);
    const [form, setForm] = useState({ username: "", password: "", role: "viewer" });
    const [deleteUserId, setDeleteUserId] = useState(null);
    const [passwordUserId, setPasswordUserId] = useState(null);
    const setF = (k, v) => setForm(f => ({...f, [k]: v}));
    async function load() {
      setLoading(true);
      try {
        // There is no GET /api/auth/users; the user list lives in the security admin payload.
        const r = await api("/api/auth/admin");
        setUsers((r.users || []).map(u => ({ ...u, role: (u.groups || []).join(", "), active: !u.disabled })));
      }
      catch (e) { onToast(e.message, "error"); }
      setLoading(false);
    }
    useEffect(() => { load(); }, []);
    const ROLE_GROUPS = { admin: ["Admin"], manager: ["Manager"], viewer: ["Users"] };
    async function create() {
      try {
        const body = { username: form.username, password: form.password, groups: ROLE_GROUPS[form.role] || ["Users"] };
        await api("/api/auth/users", { method: "POST", body: JSON.stringify(body) });
        onToast("User created"); setCreating(false); setForm({username:"",password:"",role:"viewer"}); load();
      } catch (e) { onToast(e.message, "error"); }
    }
    async function setDisabled(id, disabled) {
      try {
        await api(`/api/auth/users/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify({ disabled }) });
        onToast(disabled ? "Disabled" : "Enabled"); load();
      }
      catch (e) { onToast(e.message, "error"); }
    }
    async function del(id) {
      setDeleteUserId(null);
      try { await api(`/api/auth/users/${encodeURIComponent(id)}`, { method: "DELETE" }); onToast("Deleted"); load(); }
      catch (e) { onToast(e.message, "error"); }
    }
    return (
      <div style={{padding:24}}>
        {deleteUserId && <ConfirmModal message="Delete this user?" onConfirm={() => del(deleteUserId)} onCancel={() => setDeleteUserId(null)} />}
        {passwordUserId && (
          <PasswordModal title={`Set a password for ${passwordUserId}`} username={passwordUserId}
            note="This signs them out on all their devices. Give them the new password yourself: TeleSaved doesn't send it."
            onSave={async (_, password) => {
              await api(`/api/auth/users/${encodeURIComponent(passwordUserId)}`, { method: "PUT", body: JSON.stringify({ password }) });
              onToast(`New password set for ${passwordUserId}`);
            }}
            onClose={() => setPasswordUserId(null)} />
        )}
        <div style={{display:"flex",alignItems:"center",justifyContent:"space-between",marginBottom:16}}>
          <div style={{fontWeight:700,fontSize:18}}>👥 Users & Groups</div>
          <button className="btn btn-primary btn-sm" onClick={() => setCreating(c => !c)}>+ Add User</button>
        </div>
        {creating && (
          <div style={{background:"var(--panel-2)",borderRadius:"var(--radius)",padding:16,marginBottom:16}}>
            <div style={{display:"grid",gridTemplateColumns:"1fr 1fr 1fr",gap:10}}>
              <div><label className="field-label">Username</label><input className="field" value={form.username} onChange={e => setF("username",e.target.value)} /></div>
              <div><label className="field-label">Password</label><input className="field" type="password" value={form.password} onChange={e => setF("password",e.target.value)} /></div>
              <div>
                <label className="field-label">Role</label>
                <select className="field" value={form.role} onChange={e => setF("role",e.target.value)}>
                  <option value="admin">Admin</option>
                  <option value="manager">Manager</option>
                  <option value="viewer">Viewer</option>
                </select>
              </div>
            </div>
            <div style={{display:"flex",gap:8,marginTop:10}}>
              <button className="btn btn-primary btn-sm" onClick={create}>Create</button>
              <button className="btn btn-secondary btn-sm" onClick={() => setCreating(false)}>Cancel</button>
            </div>
          </div>
        )}
        {loading && <div style={{color:"var(--muted)"}}>Loading…</div>}
        {users.map(u => (
          <div key={u.id || u.username} style={{display:"flex",alignItems:"center",gap:12,padding:"10px 0",borderBottom:"1px solid var(--border)"}}>
            <div style={{flex:1}}>
              <div style={{fontWeight:600}}>{u.username}</div>
              <div style={{fontSize:12,color:"var(--muted)"}}>{u.role || u.group} {u.active === false ? "· disabled" : ""}</div>
            </div>
            {u.auth_backend === "local" && (
              <button className="btn btn-secondary btn-sm" onClick={() => setPasswordUserId(u.id || u.username)}>Set password</button>
            )}
            <button className="btn btn-secondary btn-sm" onClick={() => setDisabled(u.id || u.username, u.active !== false)}>{u.active !== false ? "Disable" : "Enable"}</button>
            <button className="btn btn-danger btn-sm" onClick={() => setDeleteUserId(u.id || u.username)}>Delete</button>
          </div>
        ))}
      </div>
    );
  }

  /* ─────────── AdminIdentity (OIDC single sign-on) ─────────── */
  function AdminIdentity({ onToast }) {
    const [form, setForm] = useState(null);
    const [meta, setMeta] = useState({ redirect_uri: "", available_groups: [], status: {} });
    const [secret, setSecret] = useState("");
    const [clearSecret, setClearSecret] = useState(false);
    const [mappingText, setMappingText] = useState("");
    const [saving, setSaving] = useState(false);
    const [testing, setTesting] = useState(false);
    const [testResult, setTestResult] = useState(null);
    const setF = (k, v) => setForm(f => ({...f, [k]: v}));

    function mappingsToText(m) {
      return Object.entries(m || {}).map(([k, v]) => `${k} = ${(v || []).join(", ")}`).join("\n");
    }
    function textToMappings(text) {
      const out = {};
      // Split on the LAST " = " so DN-style keys (cn=admins,cn=groups,dc=x) keep their "=".
      String(text || "").split("\n").forEach(line => {
        const i = line.lastIndexOf(" = ");
        if (i <= 0) return;
        const key = line.slice(0, i).trim();
        const targets = line.slice(i + 3).split(",").map(t => t.trim()).filter(Boolean);
        if (key && targets.length) out[key] = targets;
      });
      return out;
    }
    function applyResponse(r) {
      setForm(r.settings || {});
      setMappingText(mappingsToText((r.settings || {}).group_mappings));
      setMeta({ redirect_uri: r.redirect_uri || "", available_groups: r.available_groups || [], status: r.status || {} });
      setSecret(""); setClearSecret(false);
    }
    async function load() {
      try { applyResponse(await api("/api/auth/oidc/settings")); }
      catch (e) { onToast(e.message, "error"); }
    }
    useEffect(() => { load(); }, []);

    function payload() {
      const { client_secret_set, client_secret, ...rest } = form;
      const out = { ...rest, group_mappings: textToMappings(mappingText) };
      if (clearSecret) { out.client_secret = ""; out.clear_client_secret = true; }
      else out.client_secret = secret ? secret : "__KEEP__";
      return out;
    }
    async function save() {
      setSaving(true);
      try {
        const r = await api("/api/auth/oidc/settings", { method: "PUT", body: JSON.stringify({ settings: payload() }) });
        applyResponse(r); onToast("Identity settings saved");
      } catch (e) { onToast(e.message, "error"); }
      setSaving(false);
    }
    async function test() {
      setTesting(true); setTestResult(null);
      try {
        const res = await fetch("/api/auth/oidc/test", {
          method: "POST", credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ settings: payload() }),
        });
        const body = await res.json().catch(() => ({}));
        setTestResult(body.result || { ok: false, error: body.error || `HTTP ${res.status}` });
      } catch (e) { setTestResult({ ok: false, error: e.message }); }
      setTesting(false);
    }

    if (!form) return <div style={{padding:24,color:"var(--muted)"}}>Loading…</div>;
    const text = (k, label, opts = {}) => (
      <div>
        <label className="field-label">{label}</label>
        <input className="field" value={form[k] == null ? "" : form[k]} placeholder={opts.placeholder || ""} onChange={e => setF(k, e.target.value)} />
        {opts.hint && <div style={{fontSize:11,color:"var(--muted)",marginTop:3}}>{opts.hint}</div>}
      </div>
    );
    const check = (k, label) => (
      <label style={{display:"flex",gap:8,alignItems:"center",cursor:"pointer",fontSize:13}}>
        <input type="checkbox" checked={!!form[k]} onChange={e => setF(k, e.target.checked)} style={{accentColor:"var(--accent)"}} />
        {label}
      </label>
    );
    const defaults = form.default_groups || [];
    const toggleDefault = g => setF("default_groups", defaults.includes(g) ? defaults.filter(x => x !== g) : [...defaults, g]);
    const panel = {background:"var(--panel-2)",borderRadius:"var(--radius)",padding:16,marginBottom:16};
    return (
      <div style={{padding:24}}>
        <div style={{fontWeight:700,fontSize:18,marginBottom:6}}>🔐 Identity — Single Sign-On (OIDC)</div>
        <div style={{fontSize:12,color:"var(--muted)",marginBottom:16}}>
          OpenID Connect login (Authorization Code + PKCE), e.g. Keycloak federating FreeIPA. Local username/password login stays available.
        </div>
        <div style={panel}>
          <div style={{display:"flex",gap:20,flexWrap:"wrap",marginBottom:12}}>
            {check("enabled", "Enable OIDC login")}
            {check("auto_create_users", "Auto-create users on first login")}
            {check("sync_groups_on_login", "Sync groups on every login")}
            {check("link_ldap_accounts", "Link existing LDAP accounts (LDAP password login is then refused for them)")}
          </div>
          <div style={{fontSize:12,color:"var(--muted)"}}>
            Status: {meta.status.login_available ? "ready" : meta.status.enabled ? "enabled but not configured" : "disabled"}
            {meta.status.pyjwt_available === false && <span style={{color:"var(--danger)"}}> · PyJWT is not installed</span>}
          </div>
        </div>
        <div style={panel}>
          <div style={{fontWeight:600,marginBottom:10}}>Provider</div>
          <div style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(260px,1fr))",gap:12}}>
            {text("issuer", "Issuer URL", { placeholder: "https://sso.example.org/realms/example", hint: "Discovery is read from <issuer>/.well-known/openid-configuration" })}
            {text("client_id", "Client ID", { placeholder: "telesaved" })}
            <div>
              <label className="field-label">Client secret</label>
              <input className="field" type="password" autoComplete="new-password" value={secret} disabled={clearSecret}
                placeholder={form.client_secret_set ? "set — leave blank to keep" : "not set"} onChange={e => setSecret(e.target.value)} />
              {form.client_secret_set && (
                <label style={{display:"flex",gap:6,alignItems:"center",fontSize:11,color:"var(--muted)",marginTop:4,cursor:"pointer"}}>
                  <input type="checkbox" checked={clearSecret} onChange={e => setClearSecret(e.target.checked)} /> Clear stored secret
                </label>
              )}
            </div>
            {text("scopes", "Scopes", { placeholder: "openid profile email groups" })}
            {text("public_base_url", "Public base URL", { placeholder: "https://telesaved.example.org", hint: "Required: the address users open TeleSaved at; defines the redirect URI" })}
            {text("ca_file", "CA bundle file (optional)", { placeholder: "/etc/ipa/ca.crt", hint: "Path on the server, for a private CA" })}
            {text("button_label", "Login button label", { placeholder: "Sign in with SSO" })}
          </div>
          <div style={{marginTop:12,fontSize:12}}>
            <span style={{color:"var(--muted)"}}>Redirect URI to register at the IdP: </span>
            <code style={{background:"var(--panel)",padding:"2px 6px",borderRadius:4,wordBreak:"break-all"}}>{meta.redirect_uri || "set Public base URL first"}</code>
          </div>
        </div>
        <div style={panel}>
          <div style={{fontWeight:600,marginBottom:10}}>Claims & groups</div>
          <div style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(260px,1fr))",gap:12,marginBottom:12}}>
            {text("username_claim", "Username claim", { placeholder: "preferred_username" })}
            {text("groups_claim", "Groups claim", { placeholder: "groups" })}
          </div>
          <label className="field-label">Group mappings (one per line: <code>idp-group = TeleSaved group, …</code>)</label>
          <textarea className="field" rows={5} style={{fontFamily:"monospace",fontSize:12}} value={mappingText}
            placeholder={"admins = Admin\ncn=media,cn=groups,cn=accounts,dc=example,dc=org = Manager"} onChange={e => setMappingText(e.target.value)} />
          <div style={{fontSize:11,color:"var(--muted)",marginTop:3}}>Available groups: {meta.available_groups.join(", ")}</div>
          {(() => {
            const unknown = [...new Set(Object.values(textToMappings(mappingText)).flat().filter(g => !meta.available_groups.includes(g)))];
            return unknown.length > 0 && (
              <div className="form-error" style={{marginTop:4}}>Unknown TeleSaved group(s), ignored on save: {unknown.join(", ")}</div>
            );
          })()}
          <label className="field-label" style={{marginTop:12}}>Default groups (always added)</label>
          <div style={{display:"flex",gap:14,flexWrap:"wrap"}}>
            {meta.available_groups.map(g => (
              <label key={g} style={{display:"flex",gap:6,alignItems:"center",fontSize:13,cursor:"pointer"}}>
                <input type="checkbox" checked={defaults.includes(g)} onChange={() => toggleDefault(g)} style={{accentColor:"var(--accent)"}} />{g}
              </label>
            ))}
          </div>
        </div>
        <div style={{display:"flex",gap:8}}>
          <button className="btn btn-primary btn-sm" onClick={save} disabled={saving}>{saving ? "Saving…" : "Save"}</button>
          <button className="btn btn-secondary btn-sm" onClick={test} disabled={testing}>{testing ? "Testing…" : "Test"}</button>
        </div>
        {testResult && (
          <div style={{...panel,marginTop:16,borderLeft:`3px solid ${testResult.ok ? "var(--success)" : "var(--danger)"}`}}>
            <div style={{fontWeight:600,marginBottom:6}}>{testResult.ok ? "Provider reachable" : "Test failed"}</div>
            {testResult.error && <div className="form-error">{testResult.error}</div>}
            <div style={{fontSize:12,color:"var(--muted)",lineHeight:1.7}}>
              Discovery: {testResult.discovery ? "ok" : "—"} · JWKS: {testResult.jwks ? `${testResult.jwks_keys} signing key(s)` : "—"}
              {testResult.issuer && <div>Issuer: {testResult.issuer}</div>}
              {testResult.authorization_endpoint && <div>Authorization endpoint: {testResult.authorization_endpoint}</div>}
              {testResult.token_endpoint && <div>Token endpoint: {testResult.token_endpoint}</div>}
              {testResult.redirect_uri && <div>Redirect URI: {testResult.redirect_uri}</div>}
            </div>
          </div>
        )}
      </div>
    );
  }

  /* ─────────── AdminSystem ─────────── */
  function AdminSystem({ onToast, onPrivacyChange }) {
    const [settings, setSettings] = useState(null);
    const [saving, setSaving] = useState(false);
    async function load() {
      try { const r = await api("/api/admin/system"); setSettings(r); }
      catch (e) { onToast(e.message, "error"); }
    }
    useEffect(() => { load(); }, []);
    async function save() {
      setSaving(true);
      try {
        // Only send what this page edits. video_sources is managed on the Sources page; sending it
        // from a text box would collapse the list into one malformed source.
        const body = { auto_refresh: String(settings.auto_refresh), download_directory: settings.download_directory,
                       download_concurrency: Number(settings.download_concurrency) };
        await api("/api/admin/system", { method: "POST", body: JSON.stringify(body) });
        onToast("Settings saved");
      }
      catch (e) { onToast(e.message, "error"); }
      setSaving(false);
    }
    if (!settings) return <div style={{padding:24,color:"var(--muted)"}}>Loading…</div>;
    const setS = (k, v) => setSettings(s => ({...s, [k]: v}));
    return (
      <div style={{padding:24}}>
        <div style={{fontWeight:700,fontSize:18,marginBottom:16}}>🔧 System Settings</div>
        <div style={{background:"var(--panel-2)",borderRadius:"var(--radius)",padding:16,marginBottom:16}}>
          <div style={{marginBottom:12}}>
            <label className="field-label">Auto refresh</label>
            <select className="field" value={String(settings.auto_refresh)} onChange={e => setS("auto_refresh", e.target.value)}>
              {["10","15","30","60"].map(v => <option key={v} value={v}>Every {v} minutes</option>)}
              <option value="never">Never</option>
            </select>
          </div>
          <div style={{marginBottom:12}}>
            <label className="field-label">Download directory</label>
            <input className="field" type="text" value={settings.download_directory || ""} onChange={e => setS("download_directory", e.target.value)} />
          </div>
          <div style={{marginBottom:12}}>
            <label className="field-label">Concurrent downloads</label>
            <input className="field" type="number" style={{maxWidth:120}}
              min={settings.download_concurrency_min || 1} max={settings.download_concurrency_max || 10} step="1"
              value={settings.download_concurrency ?? 3}
              onChange={e => setS("download_concurrency", e.target.value)} />
            <div style={{fontSize:12,color:"var(--muted)",marginTop:4}}>
              How many Telegram files download at the same time, across all sources ({settings.download_concurrency_min || 1}–{settings.download_concurrency_max || 10}, default 3).
              Applies at once, no restart. Every download uses your one Telegram account, so a high number can make Telegram
              ask TeleSaved to wait (FloodWait); if that happens, lower it.
              {typeof settings.downloads_active === "number" && <> Now: {settings.downloads_active} downloading, {settings.downloads_waiting} waiting.</>}
            </div>
          </div>
          <div>
            <label className="field-label">Video sources (edit on the Sources page)</label>
            <div style={{fontSize:13,color:"var(--muted)"}}>{(settings.video_sources || []).join(", ") || "—"}</div>
          </div>
        </div>
        <button className="btn btn-primary btn-sm" onClick={save} disabled={saving}>Save Settings</button>
        {settings.listening && <NetworkAddresses listening={settings.listening} />}
        <PlaybackCopiesSettings onToast={onToast} />
        <PrivacySettings onToast={onToast} onChange={onPrivacyChange} />
      </div>
    );
  }

  function NetworkAddresses({ listening }) {
    const names = { "0.0.0.0": "All IPv4 addresses of this server", "::": "All IPv6 addresses of this server" };
    const local = a => a === "::1" || a.startsWith("127.");
    const here = listening.this_address && !local(listening.this_address) ? listening.this_address : "";
    const example = JSON.stringify([here || "192.168.1.10", "127.0.0.1"]).replace(",", ", ");
    const note = {fontSize:12,color:"var(--muted)",marginTop:8};
    return (
      <div style={{marginTop:24}}>
        <div style={{fontWeight:700,fontSize:16,marginBottom:8}}>🌐 Network addresses</div>
        <div style={{background:"var(--panel-2)",borderRadius:"var(--radius)",padding:16,marginBottom:16}}>
          <div style={{fontSize:13}}>
            TeleSaved answers on port {listening.port} of: <strong>{listening.active.map(a => names[a] || a).join(", ") || "—"}</strong>
          </div>
          {listening.waiting.length > 0 && <div style={{fontSize:13,color:"var(--danger)",marginTop:8}}>
            Not available, still trying: {listening.waiting.join(", ")}. The server may not have this address, or another program uses the port. The log says which.
          </div>}
          {listening.invalid.length > 0 && <div style={{fontSize:13,color:"var(--danger)",marginTop:8}}>
            Not an IP address: {listening.invalid.join(", ")}. Correct {listening.setting}.
          </div>}
          {listening.all && <div style={note}>
            Before you invite friends, limit this to the addresses you need. Set <code>bind_host</code> in <code>config.json</code> on
            the server, then restart TeleSaved. For example: <code>"bind_host": {example}</code>.
            {here && <> You are using {here} now, so keep it in the list.</>}
          </div>}
          {!listening.all && <div style={note}>Set by {listening.setting}. A change needs a restart.</div>}
        </div>
      </div>
    );
  }

  function PrivacySettings({ onToast, onChange }) {
    const [saved, setSaved] = useState(null);
    const [enabled, setEnabled] = useState(false);
    const [minutes, setMinutes] = useState(15);
    const [pin, setPin] = useState("");
    const [repeat, setRepeat] = useState("");
    const [saving, setSaving] = useState(false);
    function show(privacy) {
      setSaved(privacy); setEnabled(privacy.enabled); setMinutes(privacy.session_timeout_minutes);
      setPin(""); setRepeat("");
    }
    useEffect(() => { api("/api/privacy/settings").then(r => show(r.privacy)).catch(e => onToast(e.message, "error")); }, []);
    async function save() {
      if (pin !== repeat) { onToast("The two PINs don't match", "error"); return; }
      setSaving(true);
      try {
        const r = await api("/api/privacy/settings", { method: "POST",
          body: JSON.stringify({ enabled, session_timeout_minutes: Number(minutes), ...(pin ? { new_pin: pin } : {}) }) });
        show(r.privacy);
        onChange(r.privacy);
        onToast(r.privacy.enabled ? "PIN lock is on" : "PIN lock is off");
      } catch (e) { onToast(e.message, "error"); }
      setSaving(false);
    }
    if (!saved) return null;
    return (
      <div style={{marginTop:24}}>
        <div style={{fontWeight:700,fontSize:16,marginBottom:8}}>🔒 Privacy PIN</div>
        <div style={{background:"var(--panel-2)",borderRadius:"var(--radius)",padding:16,marginBottom:16}}>
          <div style={{fontSize:13,color:"var(--muted)",marginBottom:12}}>
            Hides the library on a shared device until someone enters the PIN. It applies to everyone, after they
            sign in, and there is one PIN for all users.
          </div>
          <label style={{fontSize:13,display:"block",marginBottom:12}}>
            <input type="checkbox" checked={enabled} onChange={e => setEnabled(e.target.checked)} /> Lock TeleSaved with a PIN
          </label>
          <div style={{display:"flex",gap:12,flexWrap:"wrap",marginBottom:12}}>
            <div>
              <label className="field-label" htmlFor="privacy-new-pin">{saved.configured ? "New PIN (empty keeps the current one)" : "PIN (at least 4 characters)"}</label>
              <input id="privacy-new-pin" className="field" type="password" autoComplete="off" value={pin} onChange={e => setPin(e.target.value)} />
            </div>
            <div>
              <label className="field-label" htmlFor="privacy-repeat-pin">Repeat the PIN</label>
              <input id="privacy-repeat-pin" className="field" type="password" autoComplete="off" value={repeat} onChange={e => setRepeat(e.target.value)} />
            </div>
          </div>
          <label className="field-label" htmlFor="privacy-minutes">Lock after this many minutes without activity</label>
          <input id="privacy-minutes" className="field" type="number" min="1" max="1440" style={{maxWidth:120}}
            value={minutes} onChange={e => setMinutes(e.target.value)} />
        </div>
        <button className="btn btn-primary btn-sm" onClick={save} disabled={saving}>Save PIN settings</button>
      </div>
    );
  }

  const PLAYBACK_MODE_LABELS = {
    off: "Off: always play the original",
    incompatible: "Only videos browsers can't always decode (HEVC, 10-bit H.264, MPEG-4, WMV…)",
    all: "Every video",
  };
  const PLAYBACK_ENCODER_LABELS = {
    auto: "Automatic", libx264: "CPU (libx264)", h264_nvenc: "NVIDIA GPU (NVENC)",
    h264_qsv: "Intel Quick Sync (QSV)", h264_vaapi: "VA-API GPU (Intel / AMD)",
  };

  function PlaybackCopiesSettings({ onToast }) {
    const [state, setState] = useState(null);
    const [draft, setDraft] = useState(null);
    const [busy, setBusy] = useState("");
    async function load(refresh = false) {
      try {
        const r = await api("/api/admin/playback" + (refresh ? "?refresh=1" : ""));
        setState(r); setDraft(r.settings);
      } catch (e) { onToast(e.message, "error"); }
    }
    useEffect(() => { load(); }, []);
    async function save() {
      setBusy("save");
      try {
        const r = await api("/api/admin/playback", { method: "POST", body: JSON.stringify(draft) });
        setState(r); setDraft(r.settings); onToast("Playback copy settings saved");
      } catch (e) { onToast(e.message, "error"); }
      setBusy("");
    }
    async function backfill() {
      setBusy("backfill");
      try {
        await api("/api/jobs/enqueue", { method: "POST", body: JSON.stringify({ task: "playback_copies" }) });
        onToast("Queued as a background job");
      } catch (e) { onToast(e.message, "error"); }
      setBusy("");
    }
    if (!state || !draft) return null;
    const enc = state.encoders || {};
    const box = {background:"var(--panel-2)",borderRadius:"var(--radius)",padding:16,marginTop:24};
    return (
      <div style={box} data-testid="playback-copies-settings">
        <div style={{fontWeight:700,marginBottom:6}}>🎞 Browser playback copies</div>
        <div style={{fontSize:13,color:"var(--muted)",marginBottom:12,maxWidth:720}}>
          TeleSaved keeps every original untouched. Some originals, mostly HEVC (H.265) phone videos, play only
          their sound in Firefox and in Chrome without hardware HEVC support. For those, TeleSaved can keep a
          second copy in H.264 that every browser plays. Players use the copy; downloads, search and AI analysis
          use the original. Copies take disk space (often half to all of the original's size) and encoding uses
          CPU, or the GPU if one works.
        </div>
        <div style={{marginBottom:12}}>
          <label className="field-label">Make copies for</label>
          <select className="field" value={draft.mode} onChange={e => setDraft({...draft, mode: e.target.value})}>
            {state.modes.map(m => <option key={m} value={m}>{PLAYBACK_MODE_LABELS[m] || m}</option>)}
          </select>
        </div>
        <div style={{marginBottom:12}}>
          <label className="field-label">Encoder</label>
          <select className="field" value={draft.encoder} onChange={e => setDraft({...draft, encoder: e.target.value})}>
            {Object.keys(PLAYBACK_ENCODER_LABELS).map(k => (
              <option key={k} value={k} disabled={k !== "auto" && !enc[k]}>
                {PLAYBACK_ENCODER_LABELS[k]}{k === "auto" ? ` (uses ${PLAYBACK_ENCODER_LABELS[state.encoder_in_use] || state.encoder_in_use})` : enc[k] ? "" : " — not available"}
              </option>
            ))}
          </select>
          <div style={{fontSize:12,color:"var(--muted)",marginTop:4}}>
            A GPU encoder is several times faster. VA-API and Quick Sync need the telesaved user in the
            <code> render</code> group; the package adds it on install.{" "}
            <a href="#" onClick={e => { e.preventDefault(); load(true); }}>Check again</a>
          </div>
        </div>
        <div style={{marginBottom:12}}>
          <label className="field-label">Quality ({draft.quality}; lower is better and bigger)</label>
          <input className="field" type="range" min="16" max="35" value={draft.quality}
                 onChange={e => setDraft({...draft, quality: Number(e.target.value)})} />
        </div>
        <div style={{fontSize:12,color:"var(--muted)",marginBottom:12}}>
          {state.usage.copies} cop{state.usage.copies === 1 ? "y" : "ies"} using {state.usage.human}
          {state.encoding ? ` · ${state.encoding} encoding` : ""}{state.queued ? ` · ${state.queued} queued` : ""}
          {state.failed ? ` · ${state.failed} failed this run (see the log)` : ""}
        </div>
        <div style={{display:"flex",gap:8,flexWrap:"wrap"}}>
          <button className="btn btn-primary btn-sm" onClick={save} disabled={!!busy}>Save</button>
          <button className="btn btn-secondary btn-sm" onClick={backfill} disabled={!!busy || state.settings.mode === "off"}
                  title={state.settings.mode === "off" ? "Turn copies on and save first" : "Check every video's codec and make the copies these settings call for; also removes unused copies"}>
            Make copies for existing videos
          </button>
        </div>
      </div>
    );
  }

  /* ─────────── AdminLogs ─────────── */
  function AdminLogs({ onToast }) {
    const [logs, setLogs] = useState("");
    const [feedback, setFeedback] = useState([]);
    const [auditEntries, setAuditEntries] = useState(null);
    const [tab, setTab] = useState("logs");
    async function loadLogs() {
      try { const r = await api("/api/admin/logs"); setLogs(Array.isArray(r.lines) ? r.lines.join("\n") : (typeof r === "string" ? r : "")); }
      catch (e) { onToast(e.message, "error"); }
    }
    async function loadFeedback() {
      try { const r = await api("/api/admin/feedback"); setFeedback(Array.isArray(r.history) ? r.history : []); }
      catch (e) { onToast(e.message, "error"); }
    }
    async function loadAuditLog() {
      try { const r = await api("/api/admin/audit-log?limit=500"); setAuditEntries(r.entries || []); }
      catch (e) { onToast(e.message, "error"); setAuditEntries([]); }
    }
    useEffect(() => { loadLogs(); loadFeedback(); }, []);
    useEffect(() => { if (tab === "audit" && auditEntries === null) loadAuditLog(); }, [tab]);
    return (
      <div style={{padding:24}}>
        <div style={{fontWeight:700,fontSize:18,marginBottom:16}}>📋 Logs</div>
        <div style={{display:"flex",gap:8,marginBottom:16}}>
          <button className={`btn btn-sm ${tab==="logs"?"btn-primary":"btn-secondary"}`} onClick={() => setTab("logs")}>System Logs</button>
          <button className={`btn btn-sm ${tab==="feedback"?"btn-primary":"btn-secondary"}`} onClick={() => setTab("feedback")}>Feedback</button>
          <button className={`btn btn-sm ${tab==="audit"?"btn-primary":"btn-secondary"}`} onClick={() => setTab("audit")}>Audit Log</button>
        </div>
        {tab === "logs" && (
          <div>
            <button className="btn btn-secondary btn-sm" style={{marginBottom:8}} onClick={loadLogs}>↻ Refresh</button>
            <pre style={{background:"var(--panel-2)",borderRadius:"var(--radius)",padding:12,maxHeight:500,overflowY:"auto",fontSize:11,lineHeight:1.7,whiteSpace:"pre-wrap",wordBreak:"break-all",color:"var(--muted)"}}>{logs || "No log data"}</pre>
          </div>
        )}
        {tab === "feedback" && (
          feedback.length === 0 ? <div style={{color:"var(--muted)"}}>No feedback yet.</div>
          : feedback.map((f, i) => (
            <div key={i} style={{padding:"10px 0",borderBottom:"1px solid var(--border)"}}>
              <div style={{fontSize:13}}>{f.message || JSON.stringify(f)}</div>
              <div style={{fontSize:11,color:"var(--muted)",marginTop:3}}>{f.created_at || ""}</div>
            </div>
          ))
        )}
        {tab === "audit" && (
          <div>
            <button className="btn btn-secondary btn-sm" style={{marginBottom:12}} onClick={loadAuditLog}>↻ Refresh</button>
            {auditEntries === null
              ? <div style={{color:"var(--muted)"}}>Loading…</div>
              : auditEntries.length === 0
                ? <div style={{color:"var(--muted)"}}>No audit events yet.</div>
                : (
                  <table style={{width:"100%",borderCollapse:"collapse",fontSize:12}}>
                    <thead>
                      <tr style={{borderBottom:"1px solid var(--border)",color:"var(--muted)",textAlign:"left"}}>
                        <th style={{padding:"4px 10px 4px 0",whiteSpace:"nowrap"}}>When</th>
                        <th style={{padding:"4px 10px 4px 0"}}>Actor</th>
                        <th style={{padding:"4px 10px 4px 0"}}>Action</th>
                        <th style={{padding:"4px 0"}}>Detail</th>
                      </tr>
                    </thead>
                    <tbody>
                      {auditEntries.map(e => (
                        <tr key={e.id} style={{borderBottom:"1px solid var(--border)"}}>
                          <td style={{padding:"5px 10px 5px 0",whiteSpace:"nowrap",color:"var(--muted)"}}>{e.created_at}</td>
                          <td style={{padding:"5px 10px 5px 0",fontWeight:500}}>{e.actor}</td>
                          <td style={{padding:"5px 10px 5px 0"}}><code style={{fontSize:11,background:"var(--panel-2)",padding:"1px 5px",borderRadius:3}}>{e.action}</code></td>
                          <td style={{padding:"5px 0",color:"var(--fg)"}}>{e.detail}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )
            }
          </div>
        )}
      </div>
    );
  }

  /* ─────────── AdminPage router ─────────── */
  function AdminPage({ adminTab, setAdminTab, onToast, permissions, onPrivacyChange }) {
    switch (adminTab) {
      case "dashboard":  return <AdminDashboard onToast={onToast} />;
      case "sources":    return <AdminSources onToast={onToast} permissions={permissions} />;
      case "review":     return <AdminReviewStudio onToast={onToast} permissions={permissions} />;
      case "tags":       return <AdminTagManagement onToast={onToast} />;
      // The old Scoring screen now lives in AI Tag Studio (CAP-13); old links land on its Scoring tab.
      case "scoring":    return <AdminTagManagement key="scoring" onToast={onToast} initialTab="scoring" />;
      case "users":      return <AdminUsers onToast={onToast} />;
      case "identity":   return <AdminIdentity onToast={onToast} />;
      case "system":     return <AdminSystem onToast={onToast} onPrivacyChange={onPrivacyChange} />;
      case "logs":       return <AdminLogs onToast={onToast} />;
      default:           return <AdminDashboard onToast={onToast} />;
    }
  }

  /* ─────────── ConnectivityBanner ─────────── */
  function ConnectivityBanner({ status }) {
    if (!status || status === "online" || status === "ok" || status === "connected") return null;
    return (
      <div style={{background:"var(--warning)",color:"#000",padding:"8px 16px",fontSize:13,fontWeight:500,display:"flex",alignItems:"center",gap:8,position:"relative"}}>
        ⚠ No internet connection — Telegram sync paused. Your library is still available.
      </div>
    );
  }

  /* ─────────── App ─────────── */
  /* ─────────── hash router helpers ─────────── */
  function parseHash() {
    // Hash format: #/view  or  #/item/ENCODED_PATH  or  #/admin/TAB
    const hash = window.location.hash.replace(/^#\/?/, "");
    if (!hash) return { view: "library", adminTab: "dashboard", detailPath: null };
    const parts = hash.split("/");
    const view = parts[0] || "library";
    if (view === "item") {
      const encoded = parts.slice(1).join("/");
      return { view: "detail", adminTab: "dashboard", detailPath: encoded ? decodeURIComponent(encoded) : null };
    }
    if (view === "admin") {
      return { view: "admin", adminTab: parts[1] || "dashboard", detailPath: null };
    }
    return { view, adminTab: "dashboard", detailPath: null };
  }

  function buildHash(view, { adminTab, detailPath } = {}) {
    if (view === "detail" && detailPath) return `#/item/${encodeURIComponent(detailPath)}`;
    if (view === "admin" && adminTab) return `#/admin/${adminTab}`;
    return `#/${view}`;
  }

  function App() {
    const initial = parseHash();
    const [appState, setAppState] = useState("loading"); // loading | setup | restart | login | locked | ready | error
    const [accountsKept, setAccountsKept] = useState(false);
    const [authError, setAuthError] = useState("");
    const [bootstrapRequired, setBootstrapRequired] = useState(false);
    const [oidcLogin, setOidcLogin] = useState(null);
    const [currentUser, setCurrentUser] = useState(null);
    const [localUsername, setLocalUsername] = useState(null); // null for LDAP and single sign-on users
    const [permissions, setPermissions] = useState([]);
    const [privacy, setPrivacy] = useState(null);
    const [connectivityStatus, setConnectivityStatus] = useState(null);
    const [view, setViewState] = useState(initial.view);
    const [adminTab, setAdminTabState] = useState(initial.adminTab);
    const [detailPath, setDetailPath] = useState(initial.detailPath);
    const [toast, setToast] = useState({ message: "", type: "success" });

    function showToast(message, type = "success") {
      setToast({ message, type });
    }

    // Keep hash in sync whenever view/adminTab/detailPath change
    function setView(v, opts = {}) {
      setViewState(v);
      if (v !== "detail") setDetailPath(null);
      const hash = buildHash(v, { adminTab: opts.adminTab || adminTab, detailPath: opts.detailPath || null });
      window.history.pushState(null, "", hash);
    }
    function setAdminTab(t) {
      setAdminTabState(t);
      window.history.pushState(null, "", buildHash("admin", { adminTab: t }));
    }

    // Listen for browser back/forward
    useEffect(() => {
      function onPop() {
        const { view: v, adminTab: t, detailPath: p } = parseHash();
        setViewState(v);
        setAdminTabState(t);
        setDetailPath(p);
      }
      window.addEventListener("popstate", onPop);
      return () => window.removeEventListener("popstate", onPop);
    }, []);

    async function checkAuth(retries = 2) {
      try {
        const health = await api("/api/health");
        if (health && health.restart_required) { setAppState("restart"); return; }
        if (health && health.setup_required) {
          // With an account from an unfinished attempt, only an admin may use the setup calls: sign in first.
          const { bootstrap_required, authenticated } = await api("/api/auth/status");
          if (bootstrap_required || authenticated) { setAppState("setup"); return; }
        }
        setConnectivityStatus(health?.connectivity_status || null);
        const auth = await api("/api/auth/status");
        setOidcLogin((auth && auth.oidc) || null);
        if (!auth || auth.bootstrap_required) { setBootstrapRequired(true); setAppState("login"); return; }
        if (!auth.authenticated) { setBootstrapRequired(false); setAppState("login"); return; }
        setCurrentUser((auth.user && (auth.user.display_name || auth.user.username || auth.user.id)) || auth.username || "user");
        setLocalUsername(auth.user?.auth_backend === "local" ? auth.user.username : null);
        setPermissions(auth.permissions || []);
        const { privacy: lock } = await api("/api/privacy/status");
        setPrivacy(lock);
        setAuthError("");
        setAppState(lock.unlocked ? "ready" : "locked");
      } catch (e) {
        if (e instanceof AuthError) { setAppState("login"); return; }
        // Retry once on transient network errors (e.g. backend still starting)
        if (retries > 0) {
          await new Promise(r => setTimeout(r, 2000));
          return checkAuth(retries - 1);
        }
        setAuthError(e.message || "Cannot reach server");
        setAppState("error");
      }
    }

    useEffect(() => { checkAuth(); }, []);

    // Any request refused with 423 means the PIN is needed again.
    useEffect(() => {
      const onLocked = () => setAppState(s => (s === "ready" ? "locked" : s));
      window.addEventListener("telesaved-locked", onLocked);
      return () => window.removeEventListener("telesaved-locked", onLocked);
    }, []);
    async function lock() {
      // The server first: the lock screen asks it whether TeleSaved is locked.
      try { await api("/api/privacy/lock", { method: "POST" }); } catch {}
      setAppState("locked");
    }
    useIdleLock(appState === "ready" && privacy?.enabled ? privacy.session_timeout_minutes : 0, lock);

    // Poll connectivity with exponential backoff — catch AuthError to redirect
    const _pollBackoff = useRef(30000);
    useInterval(async () => {
      if (appState !== "ready") return;
      try {
        const h = await api("/api/health");
        setConnectivityStatus(h?.connectivity_status || null);
        _pollBackoff.current = 30000; // reset on success
      } catch (e) {
        if (e instanceof AuthError) { setAppState("login"); return; }
        // Back off up to 5 min on repeated failures
        _pollBackoff.current = Math.min(_pollBackoff.current * 2, 300000);
      }
    }, _pollBackoff.current);

    async function handleLogin(username) {
      setCurrentUser(username);
      await checkAuth();
    }

    async function handleLogout() {
      try { await api("/api/auth/logout", { method: "POST" }); } catch {}
      setCurrentUser(null);
      setPermissions([]);
      setAppState("login");
      window.history.pushState(null, "", "#/library");
    }

    function openItem(path) {
      setDetailPath(path);
      setViewState("detail");
      window.history.pushState(null, "", buildHash("detail", { detailPath: path }));
    }
    function closeItem() {
      setDetailPath(null);
      setViewState("library");
      window.history.pushState(null, "", "#/library");
    }

    // Loading
    if (appState === "loading") {
      return (
        <div style={{minHeight:"100vh",display:"flex",alignItems:"center",justifyContent:"center",background:"var(--bg)"}}>
          <div style={{textAlign:"center",color:"var(--muted)"}}>
            <div style={{width:48,height:48,borderRadius:12,background:"linear-gradient(135deg,var(--accent),var(--accent-2))",display:"flex",alignItems:"center",justifyContent:"center",fontWeight:800,fontSize:20,margin:"0 auto 16px"}}>T</div>
            <div>Loading TeleSaved AI…</div>
          </div>
        </div>
      );
    }

    // Server unreachable — after retries
    if (appState === "error") {
      return (
        <div style={{minHeight:"100vh",display:"flex",alignItems:"center",justifyContent:"center",background:"var(--bg)"}}>
          <div style={{textAlign:"center",maxWidth:400}}>
            <div style={{width:48,height:48,borderRadius:12,background:"var(--danger)",display:"flex",alignItems:"center",justifyContent:"center",fontWeight:800,fontSize:20,margin:"0 auto 16px",opacity:0.85}}>!</div>
            <div style={{fontWeight:700,fontSize:16,marginBottom:8}}>Cannot connect to TeleSaved</div>
            <div style={{color:"var(--muted)",fontSize:13,marginBottom:20}}>{authError || "The backend is not responding. Check that the service is running."}</div>
            <button className="btn btn-primary btn-sm" onClick={() => { setAppState("loading"); checkAuth(); }}>Retry</button>
          </div>
        </div>
      );
    }

    // Setup wizard
    if (appState === "setup") {
      return <SetupWizard onComplete={saved => { setAccountsKept(!!saved.existing_accounts); setAppState("restart"); }} />;
    }
    if (appState === "restart") {
      return <SetupRestart accountsKept={accountsKept} onReady={() => checkAuth()} />;
    }

    // Login
    if (appState === "login") {
      return <LoginPage bootstrapRequired={bootstrapRequired} onLogin={handleLogin} oidc={oidcLogin} />;
    }

    if (appState === "locked") {
      return <LockScreen onUnlocked={() => checkAuth()} onLogout={handleLogout} />;
    }

    // Main app shell
    return (
      <div className="app">
        <Sidebar view={view} setView={v => setView(v)}
          adminTab={adminTab} setAdminTab={setAdminTab}
          currentUser={currentUser} localUsername={localUsername} onToast={showToast} onLogout={handleLogout} onLock={privacy?.enabled ? lock : null} permissions={permissions} />
        <div className="main">
          <ConnectivityBanner status={connectivityStatus} />
          <Toast message={toast.message} type={toast.type} onDismiss={() => setToast({ message: "", type: "success" })} />

          {view === "detail" && detailPath && (
            <ItemDetailPage path={detailPath} onBack={closeItem} onToast={showToast} permissions={permissions} />
          )}
          {view === "library" && (
            <LibraryPage onOpen={openItem} onToast={showToast} />
          )}
          {view === "watch-later" && <WatchLaterPage onOpen={openItem} onToast={showToast} />}
          {view === "personal"    && <PersonalPage onOpen={openItem} onToast={showToast} />}
          {view === "collections" && <CollectionsPage onToast={showToast} />}
          {view === "trash"       && <TrashPage onToast={showToast} />}
          {view === "downloads"   && <DownloadsPage onToast={showToast} />}
          {view === "jobs"        && <JobsPage onToast={showToast} />}
          {view === "admin"       && <AdminPage adminTab={adminTab} setAdminTab={setAdminTab} onToast={showToast} permissions={permissions} onPrivacyChange={setPrivacy} />}
        </div>
      </div>
    );
  }

  const root = createRoot(document.getElementById("root"));
  root.render(<App />);
