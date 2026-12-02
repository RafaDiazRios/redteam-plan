import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  BarChart3, Bot, ChevronDown, ChevronUp, Download, FileText, Loader2, RotateCcw, Send, Sparkles,
} from 'lucide-react';
import { useApp } from '../context';
import { useTranslation } from '../i18n/translations';
import { Chip, ErrorNote, PageHeader, ProgressBar, StatusBadge } from '../components';

// Mini-renderizador Markdown (títulos, listas, negritas) — sin dependencias
function MdLine({ line }) {
  const parts = line.split(/\*\*(.+?)\*\*/g);
  return <p className="whitespace-pre-wrap">{parts.map((part, i) => (i % 2 === 1 ? <strong key={i}>{part}</strong> : part))}</p>;
}

function Markdown({ text = '' }) {
  return (
    <div className="space-y-1">
      {String(text).split('\n').map((line, i) => {
        if (line.startsWith('### ') || line.startsWith('## ')) {
          return <p key={i} className="font-bold text-sm mt-2">{line.replace(/^#+\s/, '')}</p>;
        }
        if (line.startsWith('- ')) {
          return (
            <div key={i} className="flex gap-2">
              <span className="text-gray-600">•</span>
              <div className="flex-1"><MdLine line={line.slice(2)} /></div>
            </div>
          );
        }
        if (/^\d+\.\s/.test(line)) {
          return (
            <div key={i} className="flex gap-2">
              <span className="text-red-400 font-bold">{line.match(/^\d+/)[0]}.</span>
              <div className="flex-1"><MdLine line={line.replace(/^\d+\.\s*/, '')} /></div>
            </div>
          );
        }
        if (line.trim() === '') return <div key={i} className="h-1" />;
        return <MdLine key={i} line={line} />;
      })}
    </div>
  );
}

function Results() {
  const { lang, apiBase } = useApp();
  const { t } = useTranslation(lang);
  const [searchParams, setSearchParams] = useSearchParams();
  const planId = searchParams.get('plan') || '';
  const [plans, setPlans] = useState([]);
  const [data, setData] = useState(null);
  const [briefing, setBriefing] = useState(null);
  const [briefingLoading, setBriefingLoading] = useState(false);
  const [msgs, setMsgs] = useState([]);
  const [input, setInput] = useState('');
  const [thinking, setThinking] = useState(false);
  const [error, setError] = useState('');
  const [openTest, setOpenTest] = useState(null);
  const chatEndRef = useRef(null);

  const loadPlans = useCallback(async () => {
    try {
      const res = await fetch(`${apiBase}/api/plans`);
      if (res.ok) setPlans(await res.json());
    } catch (err) { /* silencioso */ }
  }, [apiBase]);

  const loadData = useCallback(async () => {
    if (!planId) { setData(null); return; }
    try {
      const res = await fetch(`${apiBase}/api/plans/${planId}`);
      if (!res.ok) throw new Error('bad');
      setData(await res.json());
      setError('');
    } catch (err) {
      setError(t('common.apiError'));
    }
  }, [apiBase, planId, t]);

  const loadBriefing = useCallback(async () => {
    if (!planId) { setBriefing(null); return; }
    setBriefingLoading(true);
    try {
      const res = await fetch(`${apiBase}/api/companion/briefing/${planId}`);
      const out = await res.json();
      if (!res.ok) throw new Error(out.detail || t('common.error'));
      setBriefing(out);
      setError('');
    } catch (err) {
      setBriefing({ mode: 'local', reply: (err.message || t('common.apiError')) });
    } finally {
      setBriefingLoading(false);
    }
  }, [apiBase, planId, t]);

  const loadHistory = useCallback(async () => {
    if (!planId) { setMsgs([]); return; }
    try {
      const res = await fetch(`${apiBase}/api/companion/history/${planId}`);
      if (res.ok) setMsgs(await res.json());
    } catch (err) { /* silencioso */ }
  }, [apiBase, planId]);

  useEffect(() => { loadPlans(); }, [loadPlans]);
  useEffect(() => { setOpenTest(null); setInput(''); loadData(); loadBriefing(); loadHistory(); }, [loadData, loadBriefing, loadHistory]);

  // Si el plan está en marcha, los resultados se actualizan solos
  const running = data ? data.plan.status === 'running' : false;
  useEffect(() => {
    if (!running) return undefined;
    const iv = setInterval(loadData, 2500);
    return () => clearInterval(iv);
  }, [running, loadData]);

  useEffect(() => {
    if (chatEndRef.current) chatEndRef.current.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [msgs, thinking, briefing]);

  const send = async () => {
    const msg = input.trim();
    if (!msg || thinking || !planId) return;
    setInput('');
    setMsgs((m) => [...m, { role: 'user', content: msg }]);
    setThinking(true);
    try {
      const res = await fetch(`${apiBase}/api/companion/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ plan_id: Number(planId), message: msg }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.detail || t('common.error'));
      setMsgs((m) => [...m, { role: 'assistant', content: out.reply }]);
    } catch (err) {
      setMsgs((m) => [...m, { role: 'assistant', content: (err.message || t('common.apiError')) }]);
    } finally {
      setThinking(false);
    }
  };

  const exportResults = () => {
    if (!data) return;
    const blob = new Blob(
      [JSON.stringify({ exported_at: new Date().toISOString(), plan: data.plan, results: data.tests }, null, 2)],
      { type: 'application/json' }
    );
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `resultados_plan_${data.plan.id}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  const reportTest = data ? data.tests.find((x) => x.artifact_type === 'final_report' && x.results_json && x.results_json.report) : null;
  const findings = reportTest ? (reportTest.results_json.findings || []) : [];
  const executed = data ? data.tests.filter((x) => x.status === 'pass' || x.status === 'fail') : [];
  const pendingCount = data ? data.tests.length - executed.length : 0;

  const planSelect = (
    <select value={planId} onChange={(e) => setSearchParams(e.target.value ? { plan: e.target.value } : {})}
      className="bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-red-500">
      <option value="">{t('art.filterAll')}</option>
      {plans.map((p) => <option key={p.id} value={p.id}>#{p.id} · {p.name}</option>)}
    </select>
  );

  const exportBtn = data && executed.length > 0 && (
    <button onClick={exportResults}
      className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-gray-800 border border-gray-700 text-xs text-gray-300 hover:text-white">
      <Download size={13} /> {t('results.export')}
    </button>
  );

  const pdfBtn = data && executed.length > 0 && (
    <a href={`${apiBase}/api/plans/${data.plan.id}/report.pdf`} target="_blank" rel="noreferrer"
      className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-red-600/20 border border-red-600/40 text-xs text-red-300 hover:bg-red-600/30">
      <FileText size={13} /> {t('results.pdf')}
    </a>
  );

  const raptorRep = data ? data.tests.find((x) => x.results_json && x.results_json.tool === 'raptor_run' && x.results_json.report) : null;
  const raptorLink = raptorRep && (
    <a href={`${apiBase}/results/plan_${data.plan.id}/raptor_report.md`} target="_blank" rel="noreferrer"
      className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-gray-800 border border-gray-700 text-xs text-gray-300 hover:text-white">
      <FileText size={13} /> RAPTOR.md
    </a>
  );

  const reportLink = reportTest && (
    <a href={`${apiBase}/results/plan_${data.plan.id}/informe.html`} target="_blank" rel="noreferrer"
      className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-gray-800 border border-gray-700 text-xs text-gray-300 hover:text-white">
      <FileText size={13} /> {t('results.report')}
    </a>
  );

  const renderTestResult = (test) => (
    <div key={test.id} className="bg-gray-900/80 border border-gray-800 rounded-lg">
      <button onClick={() => setOpenTest(openTest === test.id ? null : test.id)}
        className="w-full p-4 flex flex-wrap items-center gap-3 text-left">
        <span className="text-xs text-gray-600 font-mono">#{test.order}</span>
        <span className="font-semibold text-sm flex-1">{test.title}</span>
        <Chip tone="purple">{test.tool}</Chip>
        {test.duration_ms != null && <span className="text-xs text-gray-600">{(test.duration_ms / 1000).toFixed(1)}s</span>}
        <StatusBadge status={test.status} lang={lang} />
        {openTest === test.id ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
      </button>
      {openTest === test.id && (
        <div className="border-t border-gray-800 p-4 bg-black/50 space-y-3">
          {test.error && <pre className="text-xs text-red-400 whitespace-pre-wrap">{t('common.error')}: {test.error}</pre>}
          {test.output && <pre className="text-xs text-gray-300 whitespace-pre-wrap max-h-64 overflow-y-auto">{test.output}</pre>}
          {test.results_json && (
            <div>
              <p className="text-[11px] uppercase tracking-wide text-gray-500 mb-1">JSON</p>
              <pre className="text-[11px] text-gray-400 whitespace-pre-wrap max-h-72 overflow-y-auto">
                {JSON.stringify(test.results_json, null, 2)}
              </pre>
            </div>
          )}
        </div>
      )}
    </div>
  );

  if (!planId) {
    return (
      <div>
        <PageHeader icon={BarChart3} title={t('results.title')} subtitle={t('results.subtitle')} actions={planSelect} />
        <p className="text-gray-500 text-sm">{t('results.pick')}</p>
      </div>
    );
  }

  return (
    <div>
      <PageHeader icon={BarChart3} title={t('results.title')} subtitle={t('results.subtitle')}
        actions={<>{planSelect}{exportBtn}{pdfBtn}{reportLink}{raptorLink}</>} />
      <ErrorNote message={error} />
      {!data ? (
        <p className="text-gray-500 text-sm">{t('common.loading')}</p>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 items-start">
          {/* Resultados */}
          <div className="lg:col-span-2 space-y-4">
            <div className="bg-gray-900/70 border border-gray-800 rounded-xl p-5">
              <div className="flex items-center gap-2 flex-wrap mb-3">
                <span className="font-bold">{data.plan.name}</span>
                <StatusBadge status={data.plan.status} lang={lang} />
                <Chip tone={data.plan.profile === 'stealth' ? 'green' : 'gray'}>
                  {data.plan.profile === 'stealth' ? t('profile.stealthShort') : t('profile.normal')}
                </Chip>
                <Chip tone="red">{data.plan.target}</Chip>
              </div>
              <ProgressBar passed={data.plan.progress.passed} failed={data.plan.progress.failed}
                total={data.plan.progress.total} label={t('plans.progress')} />
              {running && <p className="text-[11px] text-amber-400/80 mt-2">{t('plan.running')} — {t('results.autorefresh')}</p>}
            </div>

            {findings.length > 0 && (
              <div className="bg-gray-900/70 border border-purple-800/40 rounded-xl p-5">
                <p className="text-xs uppercase tracking-wide text-purple-300 mb-2">{t('results.findings')}</p>
                <div className="space-y-1">
                  {findings.map((f, i) => (
                    <p key={i} className="text-sm text-gray-300">
                      <span className="text-purple-400 font-mono text-xs mr-2">[{f.type}]</span>{f.detail}
                    </p>
                  ))}
                </div>
              </div>
            )}

            <div className="space-y-2">
              {executed.length === 0 ? (
                <p className="text-gray-500 text-sm">{t('results.empty')}</p>
              ) : (
                executed.map(renderTestResult)
              )}
              {pendingCount > 0 && <p className="text-xs text-gray-600">{pendingCount} {t('results.pendingNote')}</p>}
            </div>
          </div>

          {/* Companion */}
          <div className="lg:sticky lg:top-20">
            <div className="bg-gray-900/70 border border-gray-800 rounded-xl overflow-hidden">
              <div className="p-4 border-b border-gray-800 flex items-center gap-2">
                <div className="w-9 h-9 rounded-lg bg-purple-600/20 border border-purple-600/30 flex items-center justify-center">
                  <Bot size={18} className="text-purple-300" />
                </div>
                <div className="flex-1">
                  <p className="font-bold text-sm">{t('companion.title')}</p>
                  <Chip tone={briefing && briefing.mode === 'ai' ? 'green' : 'gray'}>
                    {briefing ? (briefing.mode === 'ai' ? t('companion.ai') : t('companion.local')) : '—'}
                  </Chip>
                </div>
                <button onClick={loadBriefing} title={t('companion.refresh')} disabled={briefingLoading}
                  className="p-2 rounded-lg bg-gray-800 hover:bg-gray-700 disabled:opacity-40">
                  {briefingLoading ? <Loader2 size={14} className="animate-spin" /> : <RotateCcw size={14} />}
                </button>
              </div>

              <div className="p-4 space-y-3 max-h-[60vh] overflow-y-auto">
                {briefingLoading ? (
                  <div className="flex items-center gap-2 text-sm text-gray-400">
                    <Loader2 size={14} className="animate-spin" /> {t('companion.thinking')}
                  </div>
                ) : briefing ? (
                  <div className="bg-gray-800/60 border border-gray-700 rounded-lg p-3">
                    <div className="flex items-center gap-1.5 mb-2">
                      <Sparkles size={12} className="text-yellow-400" />
                      <span className="text-[11px] uppercase tracking-wide text-gray-500">{t('companion.briefing')}</span>
                    </div>
                    <div className="text-sm text-gray-200"><Markdown text={briefing.reply} /></div>
                  </div>
                ) : null}

                {msgs.map((m, i) => (
                  m.role === 'user' ? (
                    <div key={i} className="flex justify-end">
                      <div className="bg-red-600/20 border border-red-600/30 rounded-lg px-3 py-2 max-w-[85%]">
                        <p className="text-[10px] uppercase tracking-wide text-red-300/70 mb-0.5">{t('companion.you')}</p>
                        <p className="text-sm text-gray-200 whitespace-pre-wrap">{m.content}</p>
                      </div>
                    </div>
                  ) : (
                    <div key={i} className="flex gap-2">
                      <Bot size={16} className="text-purple-300 mt-1 shrink-0" />
                      <div className="bg-gray-800/60 border border-gray-700 rounded-lg px-3 py-2 flex-1">
                        <div className="text-sm text-gray-200"><Markdown text={m.content} /></div>
                      </div>
                    </div>
                  )
                ))}

                {thinking && (
                  <div className="flex items-center gap-2 text-sm text-gray-400">
                    <Loader2 size={14} className="animate-spin" /> {t('companion.thinking')}
                  </div>
                )}
                <div ref={chatEndRef} />
              </div>

              <div className="p-3 border-t border-gray-800 flex items-center gap-2">
                <input value={input} onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => { if (e.key === 'Enter') send(); }}
                  placeholder={t('companion.placeholder')}
                  className="flex-1 bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm placeholder-gray-600 focus:outline-none focus:border-purple-500" />
                <button onClick={send} disabled={thinking || !input.trim()}
                  className="p-2.5 rounded-lg bg-purple-600 hover:bg-purple-500 disabled:opacity-40">
                  <Send size={16} />
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default Results;
