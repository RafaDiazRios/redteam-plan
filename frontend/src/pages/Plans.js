import React, { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { FolderOpen, Loader2, Plus, RotateCcw, Target, Trash2 } from 'lucide-react';
import { useApp } from '../context';
import { useTranslation } from '../i18n/translations';
import { Chip, ErrorNote, PageHeader, ProgressBar, StatusBadge } from '../components';

const DEPTHS = ['quick', 'standard', 'full'];
const METHODS = ['PTES', 'OSSTMM', 'OWASP WSTG', 'Custom'];
const PROFILES = ['normal', 'stealth', 'objective'];

export default function Plans() {
  const { lang, apiBase } = useApp();
  const { t } = useTranslation(lang);
  const navigate = useNavigate();
  const [plans, setPlans] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [aiAvailable, setAiAvailable] = useState(false);
  const [form, setForm] = useState({
    name: '', target: '', scope: '', methodology: 'PTES', depth: 'standard',
    profile: 'stealth', use_ai: false,
    objective: '', roeScope: '', roeTiers: '01', roeTier4: false,
    roeTimeout: '300', roeConn: '24', roeGap: '2', roeWindow: '',
  });

  const load = useCallback(async () => {
    try {
      const res = await fetch(`${apiBase}/api/plans`);
      if (!res.ok) throw new Error('bad');
      setPlans(await res.json());
      setError('');
    } catch (err) {
      setError(t('common.apiError'));
    } finally {
      setLoading(false);
    }
  }, [apiBase, t]);

  useEffect(() => { load(); }, [load]);

  // Polling mientras algún plan se esté ejecutando (progreso en vivo)
  useEffect(() => {
    if (!plans.some((p) => p.status === 'running')) return undefined;
    const iv = setInterval(load, 2500);
    return () => clearInterval(iv);
  }, [plans, load]);

  useEffect(() => {
    fetch(`${apiBase}/api/health`).then((r) => r.json()).then((h) => setAiAvailable(!!h.ai_available)).catch(() => {});
  }, [apiBase]);

  // El copiloto puede rellenar este formulario: evento 'redteam:copilot:fill'
  useEffect(() => {
    const handler = (event) => {
      if (!event.detail || typeof event.detail !== 'object') return;
      setForm((f) => ({ ...f, ...event.detail }));
      window.scrollTo({ top: 0, behavior: 'smooth' });
    };
    window.addEventListener('redteam:copilot:fill', handler);
    return () => window.removeEventListener('redteam:copilot:fill', handler);
  }, []);

  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));

  const isObj = form.profile === 'objective';

  const buildRoe = () => {
    const [ws, we] = String(form.roeWindow || '').split('-').map((x) => x.trim());
    const tierFlags = form.roeTiers || '';
    return {
      scope_hosts: String(form.roeScope || '').split(/[\n,]+/).map((x) => x.trim()).filter(Boolean),
      tiers_auto: {
        0: tierFlags.includes('0'), 1: tierFlags.includes('1'),
        2: tierFlags.includes('2'), 3: tierFlags.includes('3'),
      },
      tier4_allowed: !!form.roeTier4,
      approval_timeout_s: Number(form.roeTimeout) || 300,
      stealth: {
        conn_per_min: Number(form.roeConn) || 24,
        min_gap_s: Number(form.roeGap) || 2,
        window_start: ws || '', window_end: we || '',
      },
    };
  };

  const submit = async (e) => {
    e.preventDefault();
    if (!form.name.trim() || !form.target.trim()) return;
    setBusy(true);
    setError('');
    try {
      const body = { ...form };
      if (isObj) {
        body.roe = buildRoe();
        delete body.roeScope; delete body.roeTiers; delete body.roeTier4;
        delete body.roeTimeout; delete body.roeConn; delete body.roeGap; delete body.roeWindow;
      } else {
        delete body.objective;
        delete body.roeScope; delete body.roeTiers; delete body.roeTier4;
        delete body.roeTimeout; delete body.roeConn; delete body.roeGap; delete body.roeWindow;
      }
      const res = await fetch(`${apiBase}/api/plans/generate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || t('common.error'));
      navigate(`/plans/${data.id}`);
    } catch (err) {
      setError(err.message || t('common.apiError'));
    } finally {
      setBusy(false);
    }
  };

  const remove = async (id) => {
    if (!window.confirm(t('plans.deleteConfirm'))) return;
    const res = await fetch(`${apiBase}/api/plans/${id}`, { method: 'DELETE' });
    if (!res.ok) setError((await res.json()).detail || t('common.error'));
    else { setError(''); load(); }
  };

  const reset = async (id) => {
    const res = await fetch(`${apiBase}/api/plans/${id}/reset`, { method: 'POST' });
    if (!res.ok) setError((await res.json()).detail || t('common.error'));
    else { setError(''); load(); }
  };

  const inputCls = 'w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm placeholder-gray-600 focus:outline-none focus:border-red-500';

  return (
    <div>
      <PageHeader icon={Target} title={t('plans.title')} subtitle={t('plans.subtitle')} />
      <ErrorNote message={error} />

      <form onSubmit={submit} className="bg-gray-900/70 border border-gray-800 rounded-xl p-5 mb-8">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs text-gray-500 mb-1.5 uppercase tracking-wide">{t('form.name')}</label>
            <input className={inputCls} value={form.name} onChange={set('name')} placeholder={t('form.namePh')} />
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1.5 uppercase tracking-wide">{t('form.target')}</label>
            <input className={inputCls} value={form.target} onChange={set('target')} placeholder={t('form.targetPh')} />
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1.5 uppercase tracking-wide">{t('form.methodology')}</label>
            <select className={inputCls} value={form.methodology} onChange={set('methodology')}>
              {METHODS.map((m) => <option key={m} value={m}>{m}</option>)}
            </select>
            {form.methodology === 'PTES' && <p className="text-[10px] text-gray-600 mt-1.5">Estándar de facto para pentests: red, web, social, AD. Siete fases. Default de la app.</p>}
            {form.methodology === 'OSSTMM' && <p className="text-[10px] text-gray-600 mt-1.5">Métricas operacionales de seguridad: canales humano, físico, wireless, telecom, redes de datos. Más cuantitativo.</p>}
            {form.methodology === 'OWASP WSTG' && <p className="text-[10px] text-gray-600 mt-1.5">Foco en aplicaciones web: autenticación, sesiones, inyecciones, APIs, criptografía. Ideal para webapps.</p>}
            {form.methodology === 'Custom' && <p className="text-[10px] text-gray-600 mt-1.5">Sin marco fijo: la IA o tú diseñas un enfoque a medida del objetivo (IoT, OT, móvil, legacy...).</p>}
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1.5 uppercase tracking-wide">{t('form.depth')}</label>
            <select className={inputCls} value={form.depth} onChange={set('depth')}>
              {DEPTHS.map((d) => <option key={d} value={d}>{t(`depth.${d}`)}</option>)}
            </select>
            {form.depth === 'quick' && <p className="text-[10px] text-gray-600 mt-1.5">Pruebas esenciales: DoH/headers/port-scan/TLS/informe. Rápido (1-2 min).</p>}
            {form.depth === 'standard' && <p className="text-[10px] text-gray-600 mt-1.5">Añade banners, rutas web, SQLi, Windows-AD (rol DC + NTLM) y motor RAPTOR. ~2-4 min.</p>}
            {form.depth === 'full' && <p className="text-[10px] text-gray-600 mt-1.5">Añade Kerberos AS-REQ, shares SMB, traceroute y Nmap (si está instalado). ~3-6 min.</p>}
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1.5 uppercase tracking-wide">{t('form.profile')}</label>
            <select className={inputCls} value={form.profile} onChange={set('profile')}>
              {PROFILES.map((pr) => <option key={pr} value={pr}>{t(`profile.${pr}`)}</option>)}
            </select>
            {form.profile === 'normal' && <p className="text-[10px] text-gray-600 mt-1.5">Conexiones estándar, sin límites de velocidad. Para laboratorios controlados.</p>}
            {form.profile === 'stealth' && <p className="text-[10px] text-green-400/60 mt-1.5">Low & slow: DoH, 1 conexión cada 0,2-1 s, jitter, UA de Chrome. Para objetivos con EDR/SIEM/IDS.</p>}
            {form.profile === 'objective' && <p className="text-[10px] text-purple-300/70 mt-1.5">{t('plan.objectiveNote')}</p>}
          </div>
          <div className="md:col-span-2">
            <label className="block text-xs text-gray-500 mb-1.5 uppercase tracking-wide">{t('form.scope')}</label>
            <textarea rows="2" className={inputCls} value={form.scope} onChange={set('scope')} />
          </div>
          {isObj && (
            <div className="md:col-span-2 rounded-lg border border-purple-500/30 bg-purple-500/5 p-4 space-y-3">
              <div>
                <label className="block text-xs text-gray-500 mb-1.5 uppercase tracking-wide">{t('form.objective')}</label>
                <textarea rows="2" className={inputCls} value={form.objective} onChange={set('objective')} placeholder={t('form.objectivePh')} />
              </div>
              <div>
                <label className="block text-xs text-gray-500 mb-1.5 uppercase tracking-wide">{t('form.roeScope')}</label>
                <textarea rows="2" className={inputCls} value={form.roeScope} onChange={set('roeScope')} placeholder={form.target || 'corp.example.com, 10.0.0.0/16'} />
              </div>
              <div>
                <p className="text-xs text-gray-500 mb-1.5 uppercase tracking-wide">{t('form.roeTiers')}</p>
                <div className="flex flex-wrap gap-x-4 gap-y-1.5">
                  {[0, 1, 2, 3].map((i) => (
                    <label key={i} className="flex items-center gap-1.5 text-xs text-gray-400 cursor-pointer select-none">
                      <input type="checkbox" checked={form.roeTiers.includes(String(i))}
                        onChange={() => setForm((f) => ({
                          ...f,
                          roeTiers: f.roeTiers.includes(String(i)) ? f.roeTiers.replace(String(i), '') : f.roeTiers + i,
                        }))}
                        className="accent-purple-600 w-3.5 h-3.5" />
                      {t(`tier.${i}`)}
                    </label>
                  ))}
                  <label className="flex items-center gap-1.5 text-xs text-red-300/80 cursor-pointer select-none">
                    <input type="checkbox" checked={form.roeTier4}
                      onChange={() => setForm((f) => ({ ...f, roeTier4: !f.roeTier4 }))}
                      className="accent-red-600 w-3.5 h-3.5" />
                    {t('form.roeTier4')}
                  </label>
                </div>
              </div>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                <div>
                  <label className="block text-xs text-gray-500 mb-1.5">{t('form.roeTimeout')}</label>
                  <input type="number" min="15" className={inputCls} value={form.roeTimeout} onChange={set('roeTimeout')} />
                </div>
                <div>
                  <label className="block text-xs text-gray-500 mb-1.5">{t('form.roeConn')}</label>
                  <input type="number" min="1" className={inputCls} value={form.roeConn} onChange={set('roeConn')} />
                </div>
                <div>
                  <label className="block text-xs text-gray-500 mb-1.5">{t('form.roeGap')}</label>
                  <input type="number" min="0" className={inputCls} value={form.roeGap} onChange={set('roeGap')} />
                </div>
                <div>
                  <label className="block text-xs text-gray-500 mb-1.5">{t('form.roeWindow')}</label>
                  <input className={inputCls} value={form.roeWindow} onChange={set('roeWindow')} placeholder="02:00-05:00" />
                </div>
              </div>
              <p className="text-[10px] text-purple-300/60">{t('form.roeHint')}</p>
            </div>
          )}
        </div>
        <div className="flex flex-wrap items-center justify-between gap-4 mt-4">
          <label className="flex items-center gap-2 text-sm text-gray-400 cursor-pointer select-none">
            <input type="checkbox" checked={form.use_ai} onChange={() => setForm((f) => ({ ...f, use_ai: !f.use_ai }))} className="accent-red-600 w-4 h-4" />
            {t('form.useAI')}
            {!aiAvailable && <span className="text-xs text-gray-600">(sin clave)</span>}
          </label>
          <button type="submit" disabled={busy || !form.name.trim() || !form.target.trim() || (isObj && !aiAvailable)}
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-red-600 hover:bg-red-500 disabled:opacity-50 disabled:cursor-not-allowed text-sm font-semibold transition-colors">
            {busy ? <Loader2 size={16} className="animate-spin" /> : <Plus size={16} />}
            {busy ? t('plans.generating') : t('plans.generate')}
          </button>
        </div>
      </form>

      {loading ? (
        <p className="text-gray-500 text-sm">{t('common.loading')}</p>
      ) : plans.length === 0 ? (
        <p className="text-gray-500 text-sm">{t('plans.empty')}</p>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {plans.map((p) => (
            <div key={p.id} className="bg-gray-900/70 border border-gray-800 rounded-xl p-5">
              <div className="flex items-start justify-between gap-3 mb-3">
                <div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <h3 className="font-bold">{p.name}</h3>
                    <StatusBadge status={p.status} lang={lang} />
                  </div>
                  <div className="flex items-center gap-2 mt-1.5 flex-wrap">
                    <Chip tone="red"><Target size={11} /> {p.target}</Chip>
                    <Chip>{p.methodology}</Chip>
                    <Chip>{t(`depth.${p.depth}`)}</Chip>
                    <Chip tone={p.profile === 'objective' ? 'purple' : p.profile === 'stealth' ? 'green' : 'gray'}>
                      {p.profile === 'objective' ? t('profile.objectiveShort')
                        : p.profile === 'stealth' ? t('profile.stealthShort') : t('profile.normal')}
                    </Chip>
                  </div>
                </div>
                <span className="text-xs text-gray-600">#{p.id}</span>
              </div>
              <p className="text-xs text-gray-500 mb-3 line-clamp-2">{p.summary}</p>
              <ProgressBar passed={p.progress.passed} failed={p.progress.failed} total={p.progress.total} label={t('plans.progress')} />
              <div className="flex items-center gap-3 mt-3 text-xs text-gray-500">
                <span className="text-green-400">{t('plans.passed')}: {p.progress.passed}</span>
                <span className="text-red-400">{t('plans.failed')}: {p.progress.failed}</span>
                <span>{t('plans.pending')}: {p.progress.pending}</span>
              </div>
              <div className="flex items-center gap-2 mt-4">
                <button onClick={() => navigate(`/plans/${p.id}`)} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-red-600/20 border border-red-600/40 text-red-300 text-xs font-semibold hover:bg-red-600/30">
                  <FolderOpen size={13} /> {t('plans.open')}
                </button>
                <button onClick={() => reset(p.id)} disabled={p.status === 'running'} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-gray-800 border border-gray-700 text-gray-400 text-xs hover:text-white disabled:opacity-40">
                  <RotateCcw size={13} /> {t('plans.reset')}
                </button>
                <button onClick={() => remove(p.id)} disabled={p.status === 'running'} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-gray-800 border border-gray-700 text-gray-400 text-xs hover:text-white disabled:opacity-40">
                  <Trash2 size={13} /> {t('plans.delete')}
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}