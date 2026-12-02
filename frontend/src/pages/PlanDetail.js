import React, { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  ArrowLeft, BarChart3, ChevronDown, ChevronUp, FileText, Loader2, Pencil, Play, RotateCcw, Sparkles, Target,
} from 'lucide-react';
import { useApp } from '../context';
import { useTranslation } from '../i18n/translations';
import { Chip, ErrorNote, ProgressBar, StatusBadge } from '../components';

const fmtDur = (ms) => (ms == null ? '' : (ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${ms}ms`));

function PlanDetail() {
  const { lang, apiBase } = useApp();
  const { t } = useTranslation(lang);
  const { id } = useParams();
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [expanded, setExpanded] = useState(null);
  const [busyTest, setBusyTest] = useState(null);
  const [busyPlan, setBusyPlan] = useState(false);
  const [aiAvailable, setAiAvailable] = useState(false);

  const loadData = useCallback(async () => {
    try {
      const res = await fetch(`${apiBase}/api/plans/${id}`);
      if (!res.ok) throw new Error('bad');
      setData(await res.json());
      setError('');
    } catch (err) {
      setError(t('common.apiError'));
    }
  }, [apiBase, id, t]);

  useEffect(() => { loadData(); }, [loadData]);

  useEffect(() => {
    fetch(`${apiBase}/api/health`).then((r) => r.json()).then((h) => setAiAvailable(!!h.ai_available)).catch(() => {});
  }, [apiBase]);

  // Polling en vivo mientras se ejecuta el plan (o una prueba suelta)
  const anyRunning = data ? (data.plan.status === 'running' || data.tests.some((x) => x.status === 'running')) : false;
  useEffect(() => {
    if (!anyRunning) return undefined;
    const iv = setInterval(loadData, 2000);
    return () => clearInterval(iv);
  }, [anyRunning, loadData]);

  const runOne = async (test) => {
    setBusyTest(test.id);
    setError('');
    try {
      const res = await fetch(`${apiBase}/api/tests/${test.id}/execute`, { method: 'POST' });
      const out = await res.json();
      if (!res.ok) throw new Error(out.detail || t('common.error'));
      setData((prev) => (prev ? { ...prev, tests: prev.tests.map((x) => (x.id === out.id ? out : x)) } : prev));
      setTimeout(loadData, 300);
    } catch (err) {
      setError(err.message || t('common.apiError'));
    } finally {
      setBusyTest(null);
    }
  };

  const runAll = async () => {
    setBusyPlan(true);
    setError('');
    try {
      const res = await fetch(`${apiBase}/api/plans/${id}/run`, { method: 'POST' });
      const out = await res.json();
      if (!res.ok) throw new Error(out.detail || t('common.error'));
      loadData();
    } catch (err) {
      setError(err.message || t('common.apiError'));
    } finally {
      setBusyPlan(false);
    }
  };

  const resetPlan = async () => {
    setBusyPlan(true);
    setError('');
    try {
      const res = await fetch(`${apiBase}/api/plans/${id}/reset`, { method: 'POST' });
      const out = await res.json();
      if (!res.ok) throw new Error(out.detail || t('common.error'));
      setExpanded(null);
      await loadData();
    } catch (err) {
      setError(err.message || t('common.apiError'));
    } finally {
      setBusyPlan(false);
    }
  };

  const editCmd = async (test) => {
    const cmd = window.prompt(t('plan.editCmd'), test.command || '');
    if (cmd === null) return;
    try {
      const res = await fetch(`${apiBase}/api/tests/${test.id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ command: cmd }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.detail || t('common.error'));
      loadData();
    } catch (err) {
      setError(err.message || t('common.apiError'));
    }
  };

  const regenerate = async (test) => {
    if (!test.artifact_type) return;
    setBusyTest(test.id);
    setError('');
    try {
      const useAi = aiAvailable ? window.confirm(`${t('art.ai')}? (Cancelar = ${t('art.template')})`) : false;
      const res = await fetch(`${apiBase}/api/tests/${test.id}/regenerate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ use_ai: useAi }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.detail || t('common.error'));
      loadData();
    } catch (err) {
      setError(err.message || t('common.apiError'));
    } finally {
      setBusyTest(null);
    }
  };

  const renderTest = (test) => (
    <div key={test.id} className="bg-gray-900/80 border border-gray-800 rounded-lg p-4">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-xs text-gray-600 font-mono w-7">#{test.order}</span>
        <div className="flex-1 min-w-[220px]">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="font-semibold text-sm">{test.title}</span>
            <Chip tone={test.artifact_type ? 'purple' : 'gray'}>{test.tool}</Chip>
            {test.artifact_id && (
              <Link to={`/artifacts?plan=${plan.id}`}><Chip tone="gray">{test.artifact_type}</Chip></Link>
            )}
          </div>
          {test.description && <p className="text-xs text-gray-500 mt-1">{test.description}</p>}
          {test.command != null && (
            <div className="flex items-center gap-2 mt-2">
              <code className="text-[11px] text-green-300/80 bg-black/50 rounded px-2 py-1">
                {test.command.replace(/\{target\}/g, plan.target)}
              </code>
              <button onClick={() => editCmd(test)} title={t('plan.editCmd')} disabled={running}
                className="text-gray-600 hover:text-gray-300 disabled:opacity-40"><Pencil size={12} /></button>
            </div>
          )}
          {!test.command && <p className="text-[11px] text-gray-600 mt-1.5">{t('plan.noCmd')}</p>}
        </div>
        <div className="flex items-center gap-2">
          {test.duration_ms != null && <span className="text-xs text-gray-600">{fmtDur(test.duration_ms)}</span>}
          <StatusBadge status={test.status} lang={lang} />
          <button onClick={() => runOne(test)} disabled={running || busyTest === test.id} title={t('plan.run')}
            className="p-2 rounded-lg bg-gray-800 hover:bg-gray-700 disabled:opacity-40">
            {busyTest === test.id ? <Loader2 size={14} className="animate-spin" /> : <Play size={14} />}
          </button>
          {test.artifact_type && (
            <button onClick={() => regenerate(test)} disabled={running || busyTest === test.id} title={t('plan.regenerate')}
              className="p-2 rounded-lg bg-gray-800 hover:bg-gray-700 disabled:opacity-40"><Sparkles size={14} /></button>
          )}
          {(test.output || test.error || test.results_json) && (
            <button onClick={() => setExpanded(expanded === test.id ? null : test.id)}
              className="p-2 rounded-lg bg-gray-800 hover:bg-gray-700">
              {expanded === test.id ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
            </button>
          )}
        </div>
      </div>
      {expanded === test.id && (
        <div className="mt-3 bg-black/60 rounded-lg border border-gray-800 p-3 space-y-2">
          {test.error && <pre className="text-xs text-red-400 whitespace-pre-wrap">{t('common.error')}: {test.error}</pre>}
          {test.output
            ? <pre className="text-xs text-gray-300 whitespace-pre-wrap max-h-72 overflow-y-auto">{test.output}</pre>
            : (!test.error && <p className="text-xs text-gray-600">—</p>)}
          {test.results_json && (
            <pre className="text-[11px] text-gray-500 whitespace-pre-wrap max-h-60 overflow-y-auto border-t border-gray-800 pt-2">
              {JSON.stringify(test.results_json, null, 2).slice(0, 3000)}
            </pre>
          )}
        </div>
      )}
    </div>
  );

  if (!data) {
    return (
      <div>
        <button onClick={() => navigate('/')} className="inline-flex items-center gap-2 text-sm text-gray-500 hover:text-white mb-4">
          <ArrowLeft size={15} /> {t('plan.back')}
        </button>
        <p className="text-gray-500 text-sm">{error || t('common.loading')}</p>
      </div>
    );
  }

  const { plan, tests } = data;
  const phases = (plan.phases || []).slice().sort((a, b) => a.order - b.order);
  const byPhase = {};
  tests.forEach((x) => { (byPhase[x.phase] = byPhase[x.phase] || []).push(x); });
  const reportTest = tests.find((x) => x.artifact_type === 'final_report' && x.results_json && x.results_json.report);
  const running = plan.status === 'running';

  return (
    <div>
      <button onClick={() => navigate('/')} className="inline-flex items-center gap-2 text-sm text-gray-500 hover:text-white mb-4">
        <ArrowLeft size={15} /> {t('plan.back')}
      </button>
      <ErrorNote message={error} />

      <div className="bg-gray-900/70 border border-gray-800 rounded-xl p-5 mb-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <h1 className="text-lg font-bold">{plan.name}</h1>
              <StatusBadge status={plan.status} lang={lang} />
              <Chip>{plan.methodology}</Chip>
              <Chip>{t(`depth.${plan.depth}`)}</Chip>
              <Chip tone={plan.profile === 'stealth' ? 'green' : 'gray'}>
                {plan.profile === 'stealth' ? t('profile.stealthShort') : t('profile.normal')}
              </Chip>
            </div>
            <div className="flex items-center gap-2 mt-2 flex-wrap">
              <Chip tone="red"><Target size={11} /> {plan.target}</Chip>
              {plan.scope && <span className="text-xs text-gray-500">{t('plan.scope')}: {plan.scope}</span>}
            </div>
            <p className="text-xs text-gray-500 mt-2 max-w-3xl">{plan.summary}</p>
            {plan.profile === 'stealth' && (
              <p className="text-[11px] text-green-400/70 mt-1.5 max-w-3xl">{t('plan.stealthNote')}</p>
            )}
          </div>
          <div className="flex items-center gap-2">
            {tests.some((x) => x.status === 'pass' || x.status === 'fail') && (
              <>
                <Link to={`/results?plan=${plan.id}`}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-gray-800 border border-gray-700 text-xs text-gray-300 hover:text-white">
                  <BarChart3 size={13} /> {t('nav.results')}
                </Link>
                <a href={`${apiBase}/api/plans/${plan.id}/report.pdf`} target="_blank" rel="noreferrer"
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-gray-800 border border-gray-700 text-xs text-gray-300 hover:text-white">
                  <FileText size={13} /> {t('results.pdf')}
                </a>
              </>
            )}
            {reportTest && (
              <a href={`${apiBase}/results/plan_${plan.id}/informe.html`} target="_blank" rel="noreferrer"
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-gray-800 border border-gray-700 text-xs text-gray-300 hover:text-white">
                <FileText size={13} /> {t('plan.report')}
              </a>
            )}
            <button onClick={resetPlan} disabled={running || busyPlan}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-gray-800 border border-gray-700 text-xs text-gray-400 hover:text-white disabled:opacity-40">
              <RotateCcw size={13} /> {t('plans.reset')}
            </button>
            <button onClick={runAll} disabled={running || busyPlan}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-red-600 hover:bg-red-500 disabled:opacity-50 text-xs font-semibold">
              {running ? <Loader2 size={14} className="animate-spin" /> : <Play size={14} />}
              {running ? t('plan.running') : t('plan.runAll')}
            </button>
          </div>
        </div>
        <div className="mt-4">
          <ProgressBar passed={plan.progress.passed} failed={plan.progress.failed} total={plan.progress.total} label={t('plans.progress')} />
        </div>
      </div>

      {phases.map((phase) => {
        const phaseTests = (byPhase[phase.order] || []).slice().sort((a, b) => a.order - b.order);
        if (!phaseTests.length) return null;
        return (
          <section key={phase.order} className="mb-8">
            <div className="flex items-center gap-3 mb-3">
              <div className="w-7 h-7 rounded-full bg-red-600/20 border border-red-600/40 flex items-center justify-center text-xs font-bold text-red-400">
                {phase.order}
              </div>
              <h2 className="font-bold">{phase.name}</h2>
              <span className="text-xs text-gray-600">{phaseTests.length} {t('plan.tests')}</span>
            </div>
            <div className="space-y-2">{phaseTests.map(renderTest)}</div>
          </section>
        );
      })}
    </div>
  );
}

export default PlanDetail;