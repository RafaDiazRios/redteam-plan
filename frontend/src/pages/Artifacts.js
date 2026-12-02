import React, { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Boxes, ChevronDown, ChevronUp, Copy, FileCode2 } from 'lucide-react';
import { useApp } from '../context';
import { useTranslation } from '../i18n/translations';
import { Chip, ErrorNote, PageHeader } from '../components';

export default function Artefacts() {
  const { lang, apiBase } = useApp();
  const { t } = useTranslation(lang);
  const [searchParams, setSearchParams] = useSearchParams();
  const planFilter = searchParams.get('plan') || '';
  const [plans, setPlans] = useState([]);
  const [arts, setArts] = useState(null);
  const [openId, setOpenId] = useState(null);
  const [source, setSource] = useState('');
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try {
      const qs = planFilter ? `?plan_id=${planFilter}` : '';
      const res = await fetch(`${apiBase}/api/artifacts${qs}`);
      if (!res.ok) throw new Error('bad');
      setArts(await res.json());
      setError('');
    } catch (err) {
      setError(t('common.apiError'));
    }
  }, [apiBase, planFilter, t]);

  useEffect(() => { setOpenId(null); load(); }, [load]);

  useEffect(() => {
    fetch(`${apiBase}/api/plans`).then((r) => (r.ok ? r.json() : [])).then((list) => setPlans(list)).catch(() => {});
  }, [apiBase]);

  const view = async (art) => {
    if (openId === art.id) { setOpenId(null); return; }
    try {
      const res = await fetch(`${apiBase}/api/artifacts/${art.id}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || t('common.error'));
      setSource(data.source_code || '');
      setOpenId(art.id);
      setCopied(false);
      setError('');
    } catch (err) {
      setError(err.message || t('common.apiError'));
    }
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(source);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch (err) {
      setError(t('common.error'));
    }
  };

  return (
    <div>
      <PageHeader
        icon={Boxes}
        title={t('art.title')}
        subtitle={t('art.subtitle')}
        actions={(
          <select
            value={planFilter}
            onChange={(e) => setSearchParams(e.target.value ? { plan: e.target.value } : {})}
            className="bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-red-500"
          >
            <option value="">{t('art.filterAll')}</option>
            {plans.map((p) => <option key={p.id} value={p.id}>{t('art.byPlan')} #{p.id} · {p.name}</option>)}
          </select>
        )}
      />
      <ErrorNote message={error} />

      {arts === null ? (
        <p className="text-gray-500 text-sm">{t('common.loading')}</p>
      ) : arts.length === 0 ? (
        <p className="text-gray-500 text-sm">{t('art.empty')}</p>
      ) : (
        <div className="space-y-3">
          {arts.map((art) => (
            <div key={art.id} className="bg-gray-900/70 border border-gray-800 rounded-xl">
              <div className="p-4 flex flex-wrap items-center gap-3">
                <div className="w-9 h-9 rounded-lg bg-purple-600/15 border border-purple-600/30 flex items-center justify-center">
                  <FileCode2 size={16} className="text-purple-300" />
                </div>
                <div className="flex-1 min-w-[220px]">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="font-semibold text-sm">{art.name}</span>
                    <Chip tone="purple">{art.artifact_type}</Chip>
                    <Chip tone={art.generator === 'claude' ? 'green' : 'gray'}>
                      {art.generator === 'claude' ? t('art.ai') : t('art.template')}
                    </Chip>
                  </div>
                  <p className="text-[11px] text-gray-600 mt-1 font-mono">{art.file_path}</p>
                </div>
                <span className="text-[11px] text-gray-600">
                  {new Date(art.created_at).toLocaleString(lang === 'es' ? 'es-ES' : 'en-US')}
                </span>
                <button onClick={() => view(art)} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-gray-800 border border-gray-700 text-xs text-gray-300 hover:text-white">
                  {openId === art.id ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                  {openId === art.id ? t('art.hide') : t('art.view')}
                </button>
                {openId === art.id && (
                  <button onClick={copy} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-red-600/20 border border-red-600/40 text-red-300 text-xs">
                    <Copy size={13} /> {copied ? t('art.copied') : t('art.copy')}
                  </button>
                )}
              </div>
              {openId === art.id && (
                <div className="border-t border-gray-800 p-4 bg-black/40">
                  <pre className="text-[11px] leading-5 text-gray-300 font-mono overflow-x-auto max-h-96 overflow-y-auto">{source}</pre>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
