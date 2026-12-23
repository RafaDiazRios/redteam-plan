import React, { useCallback, useEffect, useState } from 'react';
import {
  Bot, CheckCircle2, FlaskConical, KeyRound, Loader2, Save, Terminal, Trash2, XCircle,
} from 'lucide-react';
import { useApp } from '../context';
import { useTranslation } from '../i18n/translations';
import { Chip, ErrorNote, PageHeader } from '../components';

const inputCls = 'w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm text-gray-200 focus:outline-none focus:border-red-500 placeholder:text-gray-600';

function Field({ label, hint, children }) {
  return (
    <label className="block">
      <span className="text-xs font-medium text-gray-400">{label}</span>
      <div className="mt-1">{children}</div>
      {hint && <span className="mt-1 block text-[10px] text-gray-600">{hint}</span>}
    </label>
  );
}

export default function SettingsPage() {
  const { lang, apiBase } = useApp();
  const { t } = useTranslation(lang);
  const [info, setInfo] = useState(null);
  const [form, setForm] = useState({ provider: '', base_url: '', model: '', api_key: '', anthropic_api_key: '', openai_api_key: '' });
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState(null);
  const [editingKeys, setEditingKeys] = useState({});

  const load = useCallback(async () => {
    try {
      const res = await fetch(`${apiBase}/api/settings/ai`);
      if (!res.ok) throw new Error('bad');
      const j = await res.json();
      setInfo(j);
      setForm((f) => ({
        ...f,
        provider: j.provider_raw || '',
        base_url: j.base_url || '',
        model: j.ai_model_raw || j.model || '',
      }));
      setError('');
      // Consola: mostrar qué IA está operativa en este momento
      console.log(
        '[IA operativa]',
        'disponible=' + j.ai_available,
        '| proveedor=' + j.provider,
        '| modelo=' + (j.ai_model_raw || j.model || '-'),
        '| claude_cli=' + j.claude_cli,
        '| raptor=' + j.raptor_present,
      );
    } catch (err) {
      setError(t('common.apiError'));
    }
  }, [apiBase, t]);

  useEffect(() => { load(); }, [load]);

  const put = async (body) => {
    const res = await fetch(`${apiBase}/api/settings/ai`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const j = await res.json();
    if (!res.ok) throw new Error(j.detail || t('common.error'));
    setInfo(j);
    return j;
  };

  const save = async () => {
    setBusy(true);
    setError('');
    setNotice('');
    setTestResult(null);
    try {
      const body = { provider: form.provider, base_url: form.base_url, model: form.model };
      if (form.api_key) body.api_key = form.api_key;
      if (form.anthropic_api_key) body.anthropic_api_key = form.anthropic_api_key;
      if (form.openai_api_key) body.openai_api_key = form.openai_api_key;
      await put(body);
      setForm((f) => ({ ...f, api_key: '', anthropic_api_key: '', openai_api_key: '' }));
      setEditingKeys({});
      setNotice(t('settings.saved'));
    } catch (err) {
      setError(err.message || t('common.apiError'));
    } finally {
      setBusy(false);
    }
  };

  const clearKey = async (field) => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await put({ [field]: '' });
      setForm((f) => ({ ...f, [field]: '' }));
      setEditingKeys((keys) => ({ ...keys, [field]: false }));
      setNotice(t('settings.saved'));
    } catch (err) {
      setError(err.message || t('common.apiError'));
    } finally {
      setBusy(false);
    }
  };

  const test = async () => {
    setTesting(true);
    setTestResult(null);
    setError('');
    try {
      const res = await fetch(`${apiBase}/api/settings/ai/test`, { method: 'POST' });
      setTestResult(await res.json());
    } catch (err) {
      setTestResult({ ok: false, error: t('common.apiError') });
    } finally {
      setTesting(false);
    }
  };

  const history = info && Array.isArray(info.history) ? info.history : [];

  const keyField = (field, label) => {
    const masked = info && {
      api_key: info.api_key_masked,
      anthropic_api_key: info.anthropic_key_masked,
      openai_api_key: info.openai_key_masked,
    }[field];
    const display = masked ? `••••••••${masked.slice(-4)}` : '';
    const hasSaved = Boolean(info && info[`${field}_hint`]);
    const editing = !hasSaved || Boolean(editingKeys[field]);
    return (
    <Field key={field} label={label}
      hint={hasSaved
        ? `${t('settings.keySaved')}: ${info[`${field}_hint`]} · ${t('settings.keyKeep')}`
        : t('settings.keyKeep')}>
      <div className="flex items-center gap-2">
        <input
          type={editing ? 'password' : 'text'}
          className={inputCls}
          autoComplete="new-password"
          readOnly={!editing}
          aria-readonly={!editing}
          placeholder={hasSaved ? '••••••••' : 'sk-… / hf_…'}
          value={hasSaved && !editing ? display : form[field]}
          onChange={(e) => setForm((f) => ({ ...f, [field]: e.target.value }))}
        />
        {hasSaved && !editing && (
          <button type="button" disabled={busy}
            onClick={() => setEditingKeys((keys) => ({ ...keys, [field]: true }))}
            className="px-2.5 py-2 rounded-lg bg-gray-800 border border-gray-700 text-[10px] text-gray-300 hover:text-white disabled:opacity-40 shrink-0">
            {t('settings.changeKey')}
          </button>
        )}
        {hasSaved && (
          <button type="button" onClick={() => clearKey(field)} disabled={busy}
            title={t('settings.clear')}
            className="p-2 rounded-lg bg-gray-800 border border-gray-700 text-gray-500 hover:text-red-400 disabled:opacity-40 shrink-0">
            <Trash2 size={14} />
          </button>
        )}
      </div>
      {hasSaved && !editing && (
        <p className="mt-1 text-[10px] text-gray-500">
          {t('settings.keyMaskedSaved')} · {t('settings.keepHint')}
        </p>
      )}
    </Field>
    );
  };

  const switchProvider = async (provider) => {
    const actual = form.provider || (info && info.provider) || '';
    if (busy || provider === actual) return;
    setBusy(true);
    setError('');
    setNotice('');
    setTestResult(null);
    setForm((f) => ({ ...f, provider }));
    try {
      const j = await put({ provider });
      if (provider === 'anthropic' && !j.anthropic_key_hint) {
        setNotice('Anthropic: añade tu clave en el bloque de claves.');
      } else if (provider === 'openai' && !j.base_url) {
        setNotice('Endpoint: completa Base URL, modelo y clave de la API y pulsa Guardar.');
      } else {
        setNotice(`${t('settings.switchHint')}: ${provider}`);
      }
    } catch (err) {
      setForm((f) => ({ ...f, provider: actual }));
      setError(err.message || t('common.apiError'));
    } finally {
      setBusy(false);
    }
  };

  const providerSwitch = (compact = false) => (
    <div className={`flex flex-wrap items-center gap-2 rounded-xl border border-purple-800/40 bg-purple-950/30 p-3 ${compact ? 'justify-center' : ''}`}
      role="group" aria-label={t('settings.provider')}>
      <span className="text-[11px] uppercase tracking-wide text-purple-300/90">{t('settings.provider')}</span>
      {[
        ['anthropic', 'Claude · Anthropic'],
        ['openai', 'OpenAI-compatible endpoint'],
      ].map(([provider, label]) => {
        const active = (form.provider || (info && info.provider)) === provider;
        return (
          <button key={provider} type="button" onClick={() => switchProvider(provider)}
            aria-pressed={active} disabled={busy}
            className={`px-3 py-1.5 rounded-lg border text-xs font-semibold transition-colors disabled:opacity-40 ${
              active ? 'border-purple-400 bg-purple-600 text-white' : 'border-gray-700 bg-gray-800 text-gray-300 hover:text-white'}`}>
            {label}
          </button>
        );
      })}
      <span className="text-[10px] text-gray-500">{t('settings.switchHint')}</span>
    </div>
  );

  return (
    <div className="max-w-3xl">
      <PageHeader icon={Bot} title={t('settings.title')} subtitle={t('settings.subtitle')} />
      {providerSwitch(false)}
      <ErrorNote message={error} />

      {notice && (
        <div className="mb-4 flex items-center gap-2 rounded-lg border border-green-600/40 bg-green-600/10 px-4 py-2.5 text-xs text-green-300">
          <CheckCircle2 size={13} className="shrink-0" /> {notice}
        </div>
      )}

      {/* estado actual */}
      <div className="bg-gray-900/70 border border-gray-800 rounded-xl p-5 mb-5">
        <h2 className="text-sm font-semibold mb-3">{t('settings.status')}</h2>
        {info ? (
          <div className="flex items-center gap-2 flex-wrap text-xs">
            <Chip tone={info.ai_available ? 'green' : 'red'}>
              {info.ai_available ? t('settings.aiOn') : t('settings.aiOff')}
            </Chip>
            <Chip tone="purple">{info.provider}</Chip>
            {info.model && <Chip>{info.model}</Chip>}
            {info.base_url && <Chip>{info.base_url}</Chip>}
            <Chip tone={info.claude_cli ? 'green' : 'amber'}>
              <Terminal size={11} /> {t('settings.cli')}: {info.claude_cli ? t('settings.cliYes') : t('settings.cliNo')}
            </Chip>
            <Chip tone={info.raptor_present ? 'green' : 'gray'}>
              {t('settings.raptor')}: {info.raptor_present ? t('settings.present') : t('settings.missing')}
            </Chip>
          </div>
        ) : (
          <p className="text-xs text-gray-500">{t('common.loading')}</p>
        )}
        {info && !info.claude_cli && (
          <p className="mt-2 text-[11px] text-amber-300/80 font-mono">npm i -g @anthropic-ai/claude-code</p>
        )}
      </div>
      {/* endpoint */}
      <div className="bg-gray-900/70 border border-gray-800 rounded-xl p-5 mb-5 space-y-4">
        <div>
          <h2 className="text-sm font-semibold">{t('settings.endpoint')}</h2>
          <p className="text-[11px] text-gray-500 mt-0.5">{t('settings.endpointNote')}</p>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <Field label={t('settings.provider')}>
            <select className={inputCls} value={form.provider}
              onChange={(e) => setForm((f) => ({ ...f, provider: e.target.value }))}>
              <option value="">{t('settings.providerAuto')}</option>
              <option value="openai">openai (endpoint compatible)</option>
              <option value="anthropic">anthropic (Claude directo)</option>
            </select>
          </Field>
          <Field label={t('settings.model')}>
            <input className={inputCls} list="model-history" placeholder="/repository/modelo.gguf · gpt-4o · claude-opus-4-5"
              value={form.model} onChange={(e) => setForm((f) => ({ ...f, model: e.target.value }))} />
            <datalist id="model-history">
              {history.filter((p) => p.model).map((p, i) => (
                <option key={`${p.base_url}:${p.model}:${i}`} value={p.model} label={p.provider} />
              ))}
            </datalist>
          </Field>
        </div>
        <Field label={t('settings.baseUrl')}>
          <input className={inputCls} list="base-url-history" placeholder="https://xxxx.endpoints.huggingface.cloud/v1 (vacío = api.anthropic.com)"
            value={form.base_url} onChange={(e) => setForm((f) => ({ ...f, base_url: e.target.value }))} />
          <datalist id="base-url-history">
            {history.filter((p) => p.base_url).map((p, i) => (
              <option key={`${p.base_url}:${i}`} value={p.base_url} label={p.model} />
            ))}
          </datalist>
        </Field>
        {keyField('api_key', t('settings.apiKey'))}
      </div>

      {/* claves de proveedores */}
      <div className="bg-gray-900/70 border border-gray-800 rounded-xl p-5 mb-5 space-y-4">
        <div className="flex items-center gap-2">
          <KeyRound size={14} className="text-amber-400" />
          <h2 className="text-sm font-semibold">{t('settings.keys')}</h2>
        </div>
        {keyField('anthropic_api_key', t('settings.anthropicKey'))}
        {keyField('openai_api_key', t('settings.openaiKey'))}
        <p className="text-[11px] text-gray-500">{t('settings.raptorNote')}</p>
      </div>

      {/* acciones */}
      <div className="flex items-center gap-3 flex-wrap">
        <button onClick={save} disabled={busy || testing}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-red-600 hover:bg-red-500 disabled:opacity-50 text-xs font-semibold">
          {busy ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />}
          {busy ? t('settings.saving') : t('settings.save')}
        </button>
        <button onClick={test} disabled={busy || testing}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-gray-800 border border-gray-700 hover:bg-gray-700 disabled:opacity-50 text-xs font-semibold">
          {testing ? <Loader2 size={14} className="animate-spin" /> : <FlaskConical size={14} />}
          {testing ? t('settings.testing') : t('settings.test')}
        </button>
      </div>

      {testResult && (
        <div className={`mt-4 rounded-xl border p-4 ${testResult.ok ? 'border-green-500/40 bg-green-500/10' : 'border-red-500/40 bg-red-500/10'}`}>
          <div className="flex items-center gap-2 text-xs font-semibold">
            {testResult.ok ? <CheckCircle2 size={14} className="text-green-400" /> : <XCircle size={14} className="text-red-400" />}
            <span className={testResult.ok ? 'text-green-300' : 'text-red-300'}>
              {testResult.ok ? t('settings.testOk') : t('settings.testFail')}
            </span>
          </div>
          {testResult.reply && (
            <p className="mt-1.5 text-xs text-green-200/80 font-mono">{testResult.reply}</p>
          )}
          {testResult.error && (
            <p className="mt-1.5 text-xs text-red-200/80 font-mono whitespace-pre-wrap break-all">{testResult.error}</p>
          )}
          {testResult.describe && (
            <p className="mt-1.5 text-[10px] text-gray-500 font-mono">
              {testResult.describe.provider} · {testResult.describe.model} · {testResult.describe.base_url}
            </p>
          )}
        </div>
      )}

      <div className="sticky bottom-3 z-30 -mx-1 px-1 py-2 bg-gray-950/95">
        {providerSwitch(true)}
      </div>

      <p className="mt-5 text-[11px] text-gray-600">{t('settings.storedNote')}{info ? ` (${info.env_file})` : ''}</p>
    </div>
  );
}

