import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  ArrowLeft, BarChart3, Bot, ChevronDown, ChevronUp, Crosshair, FileText, Loader2, Pencil, Play,
  RotateCcw, Sparkles, Square, Target, Terminal, X, Wrench, Zap,
} from 'lucide-react';
import { useApp } from '../context';
import { useTranslation } from '../i18n/translations';
import { Chip, ErrorNote, ProgressBar, StatusBadge } from '../components';

const fmtDur = (ms) => (ms == null ? '' : (ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${ms}ms`));

const objDecColor = (d) => {
  const s = d || '';
  if (s.includes('out_of_scope')) return 'text-red-400 font-bold';
  if (s.includes('deneg') || s.includes('deny') || s.includes('reject')) return 'text-amber-400';
  if (s.includes('objective_reached')) return 'text-green-400 font-bold';
  if (s === 'approve_tier') return 'text-purple-300';
  if (s === 'approve' || s === 'auto') return 'text-green-300';
  return 'text-gray-400';
};

function PlanDetail() {
  const { lang, apiBase } = useApp();
  const { t } = useTranslation(lang);
  const { id } = useParams();
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [expanded, setExpanded] = useState(null);
  const [busyTest, setBusyTest] = useState(null);
  const [busyAction, setBusyAction] = useState(null); // 'run' | 'regen'
  const [busyPlan, setBusyPlan] = useState(false);
  const [aiAvailable, setAiAvailable] = useState(false);
  const [aiModel, setAiModel] = useState('');
  const [notice, setNotice] = useState(null); // { text, planId } — aviso verde de éxito

  // --- autopilot IA ---
  const [apProg, setApProg] = useState(null); // { planId, data }
  const apActive = !!(apProg && (!apProg.data || apProg.data.status === 'running'));

  // --- modo objetivo (IA al mando, dentro del RoE) ---
  const [obj, setObj] = useState(null);      // { data, pending, objective, roe }
  const [objBusy, setObjBusy] = useState(false);
  const [objAudit, setObjAudit] = useState(null); // null = oculto; [] | [...] visible
  const [nowMs, setNowMs] = useState(Date.now());
  const objActive = !!(obj && obj.data && obj.data.status === 'running');
  const objPending = obj ? obj.pending : null;

  // --- auto-reparación con IA ---
  const [fixOffer, setFixOffer] = useState(null); // prueba fallida a la que ofrecer IA
  const [fixProg, setFixProg] = useState(null);   // { testId, planId, order, title, data }
  const [fixDismissed, setFixDismissed] = useState([]);
  const prevFailRef = useRef(null);               // null = primera carga (no ofrecer fails antiguos)
  const fixActive = !!(fixProg && (!fixProg.data || fixProg.data.status === 'running'));

  // --- consola en vivo (split-screen) ---
  const [streamTest, setStreamTest] = useState(null); // prueba mostrada en la consola
  const [streamOut, setStreamOut] = useState('');
  const [consoleOpen, setConsoleOpen] = useState(true);
  const streamIdRef = useRef(null);
  const consoleRef = useRef(null);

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

  // El copiloto puede editar pruebas/artefactos: recarga cuando avisa ('redteam:copilot:refresh')
  useEffect(() => {
    const handler = () => { loadData(); };
    window.addEventListener('redteam:copilot:refresh', handler);
    return () => window.removeEventListener('redteam:copilot:refresh', handler);
  }, [loadData]);

  useEffect(() => {
    fetch(`${apiBase}/api/health`).then((r) => r.json()).then((h) => {
      setAiAvailable(!!h.ai_available);
      setAiModel(h.ai_model ? `${h.ai_provider} · ${h.ai_model}` : '');
    }).catch(() => {});
  }, [apiBase]);

  // Polling en vivo mientras se ejecuta el plan (o una prueba suelta)
  const anyRunning = data ? (data.plan.status === 'running' || data.tests.some((x) => x.status === 'running')) : false;
  useEffect(() => {
    if (!anyRunning) return undefined;
    const iv = setInterval(loadData, 2000);
    return () => clearInterval(iv);
  }, [anyRunning, loadData]);

  // Consola: adopta la prueba en ejecución y sincroniza su estado final
  useEffect(() => {
    if (!data) return;
    const runningTest = data.tests.find((x) => x.status === 'running');
    if (runningTest) {
      if (streamIdRef.current !== runningTest.id) {
        streamIdRef.current = runningTest.id;
        setStreamOut('');
        setConsoleOpen(true);
      }
      setStreamTest(runningTest);
    } else if (streamIdRef.current != null) {
      const done = data.tests.find((x) => x.id === streamIdRef.current);
      if (done) setStreamTest(done);
    }
  }, [data]);

  // Consola: polling del fichero de stream (1 s mientras corre)
  const stId = streamTest ? streamTest.id : null;
  const stStatus = streamTest ? streamTest.status : null;
  const planId = data ? data.plan.id : null;
  useEffect(() => {
    if (!stId || !planId) return undefined;
    let cancelled = false;
    const fetchOnce = async () => {
      try {
        const res = await fetch(`${apiBase}/results/plan_${planId}/test_${stId}.stream?t=${Date.now()}`,
          { cache: 'no-store' });
        if (!res.ok) return;
        const txt = await res.text();
        if (!cancelled) setStreamOut(txt);
      } catch (err) { /* ignora: siguiente tick lo reintentará */ }
    };
    fetchOnce();
    if (stStatus === 'running') {
      const iv = setInterval(fetchOnce, 1000);
      return () => { cancelled = true; clearInterval(iv); };
    }
    return () => { cancelled = true; };
  }, [stId, stStatus, planId, apiBase]);

  // Consola: auto-scroll al final
  useEffect(() => {
    if (consoleRef.current) consoleRef.current.scrollTop = consoleRef.current.scrollHeight;
  }, [streamOut, consoleOpen]);

  const closeConsole = () => { streamIdRef.current = null; setStreamTest(null); setStreamOut(''); };

  // aviso verde: se auto-oculta a los 8 s
  useEffect(() => {
    if (!notice) return undefined;
    const to = setTimeout(() => setNotice(null), 8000);
    return () => clearTimeout(to);
  }, [notice]);

  // al cambiar de plan: reinicia el estado del autofix
  useEffect(() => {
    prevFailRef.current = null;
    setFixOffer(null);
    setFixProg(null);
    setFixDismissed([]);
    setApProg(null);
  }, [id]);

  const startAutopilot = async () => {
    setBusyPlan(true);
    setError('');
    setNotice(null);
    try {
      const res = await fetch(`${apiBase}/api/plans/${id}/autopilot`, { method: 'POST' });
      const out = await res.json();
      if (!res.ok) throw new Error(out.detail || t('common.error'));
      setApProg({ planId: data.plan.id, data: null });
      loadData();
    } catch (err) {
      setError(err.message || t('common.apiError'));
    } finally {
      setBusyPlan(false);
    }
  };

  // polling del progreso del autopilot (JSON en /results)
  const apKey = apProg ? `${apProg.planId}:${apProg.data ? apProg.data.status : 'start'}` : null;
  useEffect(() => {
    if (!apProg || (apProg.data && apProg.data.status !== 'running')) return undefined;
    let cancelled = false;
    const tick = async () => {
      try {
        const res = await fetch(`${apiBase}/results/plan_${apProg.planId}/autopilot.json?t=${Date.now()}`,
          { cache: 'no-store' });
        if (!res.ok) return;
        const json = await res.json();
        if (cancelled) return;
        setApProg((prev) => (prev ? { ...prev, data: json } : prev));
        if (json.status !== 'running') loadData();
      } catch (err) { /* reintenta en el siguiente tick */ }
    };
    tick();
    const iv = setInterval(tick, 2000);
    return () => { cancelled = true; clearInterval(iv); };
  }, [apKey, apiBase]);

  // --- lógica del modo objetivo ---
  const isObjective = data ? data.plan.profile === 'objective' : false;

  const loadObj = useCallback(async () => {
    try {
      const res = await fetch(`${apiBase}/api/plans/${id}/objective?t=${Date.now()}`, { cache: 'no-store' });
      if (!res.ok) return;
      const j = await res.json();
      setObj((prev) => {
        const wasRunning = !!(prev && prev.data && prev.data.status === 'running');
        if (wasRunning && j.status && j.status.status !== 'running') loadData();
        return { data: j.status, pending: j.pending || null, objective: j.objective, roe: j.roe };
      });
    } catch (err) { /* reintenta en el siguiente tick */ }
  }, [apiBase, id, loadData]);

  useEffect(() => {
    setObj(null);
    setObjAudit(null);
    if (isObjective) loadObj();
  }, [id, isObjective, loadObj]);

  const objPollOn = isObjective && (!obj || objActive || !!objPending);
  useEffect(() => {
    if (!objPollOn) return undefined;
    const iv = setInterval(loadObj, objPending ? 1000 : 2000);
    return () => clearInterval(iv);
  }, [objPollOn, objPending, loadObj]);

  // reloj para la cuenta atrás de la aprobación pendiente
  useEffect(() => {
    if (!objPending) return undefined;
    const iv = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(iv);
  }, [objPending]);

  const startObjective = async () => {
    setObjBusy(true);
    setError('');
    setNotice(null);
    try {
      const res = await fetch(`${apiBase}/api/plans/${id}/objective`, { method: 'POST' });
      const out = await res.json();
      if (!res.ok) throw new Error(out.detail || t('common.error'));
      setObj({ data: null, pending: null });
      loadData();
    } catch (err) {
      setError(err.message || t('common.apiError'));
    } finally {
      setObjBusy(false);
    }
  };

  const stopObjective = async () => {
    try {
      await fetch(`${apiBase}/api/plans/${id}/objective/stop`, { method: 'POST' });
    } catch (err) { /* mejor esfuerzo */ }
    loadObj();
  };

  const answerObj = async (decision) => {
    try {
      await fetch(`${apiBase}/api/plans/${id}/objective/approval`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ decision }),
      });
    } catch (err) { /* el polling lo refresca */ }
    loadObj();
  };

  const toggleObjAudit = async () => {
    if (objAudit) { setObjAudit(null); return; }
    try {
      const res = await fetch(`${apiBase}/api/plans/${id}/objective/audit?t=${Date.now()}`,
        { cache: 'no-store' });
      const j = await res.json();
      setObjAudit(j.entries || []);
    } catch (err) { setObjAudit([]); }
  };

  // detecta pruebas que acaban de fallar y ofrece la reparación con IA
  useEffect(() => {
    if (!data) return;
    const failIds = new Set(data.tests.filter((x) => x.status === 'fail').map((x) => x.id));
    if (prevFailRef.current === null) { prevFailRef.current = failIds; return; }
    const newFails = data.tests.filter((x) => x.status === 'fail' && !prevFailRef.current.has(x.id));
    prevFailRef.current = failIds;
    if (newFails.length && aiAvailable && !fixProg && !fixOffer) {
      const cand = newFails.find((x) => !fixDismissed.includes(x.id));
      if (cand) setFixOffer(cand);
    }
  }, [data, aiAvailable, fixProg, fixOffer, fixDismissed]);

  const startAutofix = async (test) => {
    setFixOffer(null);
    setNotice(null);
    setError('');
    try {
      const res = await fetch(`${apiBase}/api/tests/${test.id}/autofix`, { method: 'POST' });
      const out = await res.json();
      if (!res.ok) throw new Error(out.detail || t('common.error'));
      setFixProg({ testId: test.id, planId: data.plan.id, order: test.order, title: test.title, data: null });
    } catch (err) {
      setError(err.message || t('common.apiError'));
    }
  };

  // Mythos-Heal: auto-reparación determinista (funciona sin IA; con IA escala solo)
  const [healId, setHealId] = useState(null);

  const startHeal = async (test) => {
    setNotice(null);
    setError('');
    try {
      const res = await fetch(`${apiBase}/api/tests/${test.id}/heal`, { method: 'POST' });
      const out = await res.json();
      if (!res.ok) throw new Error(out.detail || t('common.error'));
      setHealId(test.id);
    } catch (err) {
      setError(err.message || t('common.apiError'));
    }
  };

  // mientras dura la auto-reparación, refresca; cuando termina, carga final
  useEffect(() => {
    if (!healId) return undefined;
    const iv = setInterval(loadData, 2500);
    return () => clearInterval(iv);
  }, [healId, loadData]);
  useEffect(() => {
    if (!healId || !data) return;
    const t = (data.tests || []).find((x) => x.id === healId);
    if (t && t.healing && t.healing.status !== 'running') {
      setHealId(null);
      loadData();
    }
  }, [data, healId, loadData]);

  // polling del progreso de la reparación (JSON en /results)
  const fpKey = fixProg ? `${fixProg.testId}:${fixProg.data ? fixProg.data.status : 'start'}` : null;
  useEffect(() => {
    if (!fixProg || (fixProg.data && fixProg.data.status !== 'running')) return undefined;
    let cancelled = false;
    const tick = async () => {
      try {
        const res = await fetch(
          `${apiBase}/results/plan_${fixProg.planId}/autofix_${fixProg.testId}.json?t=${Date.now()}`,
          { cache: 'no-store' });
        if (!res.ok) return;
        const json = await res.json();
        if (cancelled) return;
        setFixProg((prev) => (prev ? { ...prev, data: json } : prev));
        if (json.status !== 'running') loadData();
      } catch (err) { /* reintenta en el siguiente tick */ }
    };
    tick();
    const iv = setInterval(tick, 2000);
    return () => { cancelled = true; clearInterval(iv); };
  }, [fpKey, apiBase]);

  const runOne = async (test) => {
    setBusyTest(test.id);
    setBusyAction('run');
    setNotice(null);
    setError('');
    // optimista: marca la prueba como en ejecución para que el polling y la consola arranquen ya
    setData((prev) => (prev
      ? { ...prev, tests: prev.tests.map((x) => (x.id === test.id ? { ...x, status: 'running' } : x)) }
      : prev));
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
      setBusyAction(null);
    }
  };

  const runAll = async () => {
    setBusyPlan(true);
    setNotice(null);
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

  const emergencyStop = async () => {
    setBusyPlan(true);
    setError('');
    setNotice(null);
    try {
      const res = await fetch(`${apiBase}/api/plans/${id}/stop`, { method: 'POST' });
      const out = await res.json();
      if (!res.ok) throw new Error(out.detail || t('common.error'));
      setNotice({ text: t('results.stop'), planId: data.plan.id });
      loadData();
    } catch (err) {
      setError(err.message || t('common.apiError'));
    } finally {
      setBusyPlan(false);
    }
  };

  const stopOne = async (test) => {
    setBusyTest(test.id);
    setBusyAction('stop');
    setError('');
    try {
      const res = await fetch(`${apiBase}/api/tests/${test.id}/stop`, { method: 'POST' });
      const out = await res.json();
      if (!res.ok) throw new Error(out.detail || t('common.error'));
      loadData();
    } catch (err) {
      setError(err.message || t('common.apiError'));
    } finally {
      setBusyTest(null);
      setBusyAction(null);
    }
  };

  const resetPlan = async () => {
    setBusyPlan(true);
    setError('');
    setNotice(null);
    setFixOffer(null);
    setFixProg(null);
    setApProg(null);
    closeConsole();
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
    setBusyAction('regen');
    setNotice(null);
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
      setNotice({
        text: `${test.title}: ${t('plan.regenOk')} · ${out.generator === 'claude' ? t('art.ai') : t('art.template')}`,
        planId: data.plan.id,
      });
      loadData();
    } catch (err) {
      setError(err.message || t('common.apiError'));
    } finally {
      setBusyTest(null);
      setBusyAction(null);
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
          {test.healing && test.healing.resultado === 'healed' && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-[11px] font-semibold uppercase tracking-wide bg-green-500/15 text-green-400 border-green-500/40">
              <Zap size={10} /> {t('heal.fixed')}
            </span>
          )}
          {test.healing && test.healing.status === 'running' && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-[11px] font-semibold uppercase tracking-wide bg-amber-500/15 text-amber-400 border-amber-500/40">
              <Loader2 size={10} className="animate-spin" /> {t('heal.healing')}
            </span>
          )}
          {test.status === 'running' && (
            <button onClick={() => stopOne(test)} disabled={busyTest === test.id}
              title={t('results.stopTip')}
              className="p-2 rounded-lg bg-red-900/50 border border-red-600/60 text-red-200 disabled:opacity-40">
              <Square size={14} className="fill-current" />
            </button>
          )}
          <button onClick={() => runOne(test)} disabled={running || busyTest === test.id} title={t('plan.run')}
            className="p-2 rounded-lg bg-gray-800 hover:bg-gray-700 disabled:opacity-40">
            {busyTest === test.id && busyAction === 'run' ? <Loader2 size={14} className="animate-spin" /> : <Play size={14} />}
          </button>
          {test.artifact_type && (
            <button onClick={() => regenerate(test)} disabled={running || busyTest === test.id}
              title={aiAvailable ? t('plan.regenerate') : t('plan.regenerateLocal')}
              className="p-2 rounded-lg bg-gray-800 hover:bg-gray-700 disabled:opacity-40">
              {busyTest === test.id && busyAction === 'regen' ? <Loader2 size={14} className="animate-spin" /> : <Sparkles size={14} />}
            </button>
          )}
          {test.status === 'fail' && (test.artifact_type || test.command) && (
            <button onClick={() => startAutofix(test)}
              disabled={running || busyTest === test.id || fixActive || !aiAvailable}
              title={aiAvailable ? t('plan.fix') : t('plan.fixNoAI')}
              className="p-2 rounded-lg bg-gray-800 hover:bg-gray-700 disabled:opacity-40 text-amber-400">
              <Wrench size={14} />
            </button>
          )}
          {test.status === 'fail' && (test.artifact_type || test.command) && (
            <button onClick={() => startHeal(test)}
              disabled={running || busyTest === test.id || fixActive}
              title={t('heal.btn')}
              className="p-2 rounded-lg bg-amber-900/30 hover:bg-amber-900/50 disabled:opacity-40 text-amber-300 border border-amber-700/40">
              <Zap size={14} />
            </button>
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
          {test.diagnosis && (
            <div className="rounded-lg border border-amber-700/40 bg-amber-900/10 p-2.5">
              <p className="text-[11px] uppercase tracking-wide text-amber-300/80 mb-1">{t('heal.title')}</p>
              <pre className="text-xs text-amber-100/90 whitespace-pre-wrap">{test.diagnosis}</pre>
            </div>
          )}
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
  // consola IA (panel derecho): visible si hay una prueba en consola o la IA está trabajando
  const aiActiveAny = objActive || apActive || fixActive;
  const panelVisible = !!streamTest || aiActiveAny;
  let aiCtx = null;
  if (objActive) {
    const stage = obj.data && obj.data.stage;
    const cur = (obj.data && obj.data.current) || {};
    aiCtx = {
      label: stage === 'executing' ? t('plan.aiExecuting')
        : stage === 'awaiting_approval' ? t('plan.aiApproval')
          : stage === 'budget_wait' ? t('plan.aiWait') : t('plan.aiThinking'),
      command: cur.command || null,
      thought: cur.thought || null,
    };
  } else if (apActive) {
    const cur = apProg.data && apProg.data.current;
    aiCtx = {
      label: cur && cur.stage === 'autofix' ? t('plan.aiFixing') : t('plan.aiRunning'),
      command: null,
      thought: cur ? `#${cur.order} ${cur.title}` : null,
    };
  } else if (fixActive) {
    aiCtx = { label: t('plan.aiFixing'), command: null, thought: `#${fixProg.order} ${fixProg.title}` };
  }

  return (
    <div className={panelVisible && consoleOpen ? 'ai-console-open' : ''}>
      <button onClick={() => navigate('/')} className="inline-flex items-center gap-2 text-sm text-gray-500 hover:text-white mb-4">
        <ArrowLeft size={15} /> {t('plan.back')}
      </button>
      <ErrorNote message={error} />

      {/* peticion de aprobacion de la IA (fija, centrada arriba) */}
      {objPending && (
        <div className="fixed top-4 left-1/2 -translate-x-1/2 z-50 w-[min(720px,94vw)] rounded-xl border-2 border-red-500/70 bg-gray-950/95 shadow-2xl p-4">
          <div className="flex items-center gap-2 mb-2">
            <Crosshair size={16} className="text-red-400 shrink-0 animate-pulse" />
            <span className="text-sm font-bold text-red-300 flex-1">{t('plan.objAskTitle')}</span>
            <span className="text-[11px] text-gray-500 font-mono shrink-0">
              {Math.max(0, Math.ceil(((objPending.expires_at_epoch || 0) * 1000 - nowMs) / 1000))}s · {t('plan.objExpires')}
            </span>
          </div>
          <div className="flex items-center gap-2 flex-wrap mb-2">
            <Chip tone={objPending.tier >= 3 ? 'red' : objPending.tier === 2 ? 'amber' : 'purple'}>
              {objPending.tier_label}
            </Chip>
            <Chip tone="red"><Target size={11} /> {objPending.target}</Chip>
            <Chip>{t('plan.objImpact')}: {objPending.impact}</Chip>
            {(objPending.tactic || objPending.technique) && (
              <Chip>{[objPending.tactic, objPending.technique].filter(Boolean).join(' ')}</Chip>
            )}
          </div>
          {objPending.command && (
            <code className="block text-xs text-green-300 bg-black/60 rounded-lg px-3 py-2 mb-2 whitespace-pre-wrap break-all">
              {objPending.command}
            </code>
          )}
          {objPending.thought && (
            <p className="text-xs text-gray-300 mb-1">
              <span className="text-gray-500">{t('plan.objWhy')}: </span>{objPending.thought}
            </p>
          )}
          {objPending.stealth_note && (
            <p className="text-xs text-green-400/70 mb-2">
              <span className="text-gray-500">{t('plan.objStealth')}: </span>{objPending.stealth_note}
            </p>
          )}
          <div className="flex items-center gap-2 mt-3">
            <button onClick={() => answerObj('approve')}
              className="px-4 py-2 rounded-lg bg-green-600 hover:bg-green-500 text-white text-xs font-bold">
              {t('plan.objApprove')}
            </button>
            {objPending.tier <= 3 && (
              <button onClick={() => answerObj('approve_tier')}
                className="px-3 py-2 rounded-lg bg-purple-600 hover:bg-purple-500 text-white text-xs font-semibold">
                {t('plan.objApproveTier')}
              </button>
            )}
            <button onClick={() => answerObj('deny')}
              className="px-4 py-2 rounded-lg bg-gray-800 border border-red-500/50 text-red-300 hover:bg-gray-700 text-xs font-semibold">
              {t('plan.objDeny')}
            </button>
          </div>
        </div>
      )}

      {notice && (
        <div className="mb-4 flex items-center gap-2 rounded-lg border border-green-600/40 bg-green-600/10 px-4 py-2.5 text-xs text-green-300">
          <Sparkles size={13} className="shrink-0" />
          <span className="flex-1">{notice.text}</span>
          <Link to={`/artifacts?plan=${notice.planId}`} className="underline hover:text-white shrink-0">
            {t('plan.regenView')}
          </Link>
          <button onClick={() => setNotice(null)} className="text-green-500/60 hover:text-white shrink-0">
            <X size={13} />
          </button>
        </div>
      )}

      <div className="bg-gray-900/70 border border-gray-800 rounded-xl p-5 mb-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <h1 className="text-lg font-bold">{plan.name}</h1>
              <StatusBadge status={plan.status} lang={lang} />
              <Chip>{plan.methodology}</Chip>
              <Chip>{t(`depth.${plan.depth}`)}</Chip>
              <Chip tone={plan.profile === 'objective' ? 'purple' : plan.profile === 'stealth' ? 'green' : 'gray'}>
                {plan.profile === 'objective' ? t('profile.objectiveShort')
                  : plan.profile === 'stealth' ? t('profile.stealthShort') : t('profile.normal')}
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
            {plan.profile === 'objective' && (
              <p className="text-[11px] text-purple-300/70 mt-1.5 max-w-3xl">{t('plan.objectiveNote')}</p>
            )}
            {plan.profile === 'objective' && (
              <div className="mt-2 rounded-lg border border-purple-500/30 bg-purple-500/5 px-3 py-2 max-w-3xl">
                <p className="text-xs text-purple-200">
                  <span className="text-[10px] uppercase tracking-wide text-purple-400/70">objetivo · </span>
                  {plan.objective || '—'}
                </p>
                {plan.roe && (
                  <p className="text-[10px] text-gray-500 mt-1">
                    RoE: {((plan.roe.scope_hosts) || []).join(', ') || '—'}
                    {' · '}tiers auto: {[0, 1, 2, 3].filter((i) => plan.roe.tiers_auto && plan.roe.tiers_auto[String(i)]).join('/') || 'ninguno'}
                    {plan.roe.tier4_allowed ? ' · nivel 4 permitido (pregunta)' : ''}
                    {plan.roe.stealth && plan.roe.stealth.conn_per_min ? ` · ${plan.roe.stealth.conn_per_min}/min` : ''}
                  </p>
                )}
              </div>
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
            {plan.profile === 'objective' && (
              <button onClick={objActive ? stopObjective : startObjective}
                disabled={objBusy || (!objActive && (running || busyPlan || !aiAvailable))}
                title={aiAvailable ? `${t('plan.objTip')}${aiModel ? ` · ${aiModel}` : ''}` : t('plan.fixNoAI')}
                className={`inline-flex items-center gap-2 px-4 py-2 rounded-lg disabled:opacity-50 text-xs font-semibold ${objActive
                  ? 'bg-red-700 hover:bg-red-600 text-white'
                  : 'bg-rose-600 hover:bg-rose-500 text-white'}`}>
                {objBusy ? <Loader2 size={14} className="animate-spin" />
                  : objActive ? <Square size={12} className="fill-current" /> : <Crosshair size={14} />}
                {objActive ? t('plan.objStop') : t('plan.obj')}
              </button>
            )}
            <button onClick={startAutopilot} disabled={running || busyPlan || apActive || !aiAvailable}
              title={aiAvailable ? `${t('plan.autopilotTip')}${aiModel ? ` · ${aiModel}` : ''}` : t('plan.fixNoAI')}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-purple-600 hover:bg-purple-500 disabled:opacity-50 text-xs font-semibold">
              {apActive ? <Loader2 size={14} className="animate-spin" /> : <Bot size={14} />}
              {t('plan.autopilot')}
            </button>
            <button onClick={running ? emergencyStop : runAll} disabled={busyPlan}
              title={running ? t('results.stopTip') : t('plan.runAll')}
              className={`inline-flex items-center gap-2 px-4 py-2 rounded-lg disabled:opacity-50 text-xs font-semibold ${running ? 'bg-amber-700 hover:bg-amber-600 text-white' : 'bg-red-600 hover:bg-red-500 text-white'}`}>
              {running ? <Square size={12} className="fill-current" /> : <Play size={14} />}
              {running ? t('results.stop') : busyPlan ? <Loader2 size={14} className="animate-spin" /> : t('plan.runAll')}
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

      {/* progreso del autopilot IA */}
      {apProg && (
        <div className="mb-6 rounded-xl border border-purple-500/40 bg-purple-500/10 p-4">
          <div className="flex items-center gap-2">
            <Bot size={15} className="text-purple-300 shrink-0" />
            <span className="text-sm font-semibold text-purple-200 flex-1">
              {t('plan.autopilot')}{aiModel ? ` · ${aiModel}` : ''}
            </span>
            {apActive
              ? <Loader2 size={14} className="animate-spin text-purple-300" />
              : (
                <button onClick={() => setApProg(null)} className="text-gray-400 hover:text-white">
                  <X size={14} />
                </button>
              )}
          </div>
          <div className="mt-2 text-xs text-purple-200/80 space-y-1">
            {!apProg.data && <p>{t('plan.apStarting')}</p>}
            {apProg.data && (
              <p>
                {apProg.data.done}/{apProg.data.total} {t('plan.tests')}
                {apProg.data.current && apProg.data.status === 'running' && (
                  <span>
                    {' · '}#{apProg.data.current.order} {apProg.data.current.title}
                    {' '}({apProg.data.current.stage === 'autofix' ? t('plan.apFixing') : t('plan.apRunning')})
                  </span>
                )}
              </p>
            )}
            {apProg.data && (
              <p>
                {t('plan.apFixed')}: {(apProg.data.fixed || []).length}
                {' · '}{t('plan.apUnfixable')}: {(apProg.data.unfixable || []).length}
              </p>
            )}
            {apProg.data && apProg.data.status !== 'running' && (
              <p className={`font-semibold ${apProg.data.status === 'done' ? 'text-green-300' : 'text-amber-300'}`}>
                {apProg.data.message}
              </p>
            )}
          </div>
          {apActive && apProg.data && (
            <div className="mt-2 h-1.5 bg-black/30 rounded-full overflow-hidden">
              <div className="h-full bg-purple-400 transition-all"
                style={{ width: `${apProg.data.total ? Math.round(100 * apProg.data.done / apProg.data.total) : 0}%` }} />
            </div>
          )}
        </div>
      )}

      {/* progreso del modo objetivo (IA al mando) */}
      {isObjective && obj && (
        <div className={`mb-6 rounded-xl border p-4 ${obj.data && obj.data.status === 'halted'
          ? 'border-red-500/60 bg-red-500/10'
          : obj.data && obj.data.achieved
            ? 'border-green-500/50 bg-green-500/10'
            : 'border-rose-500/40 bg-rose-500/10'}`}>
          <div className="flex items-center gap-2">
            <Crosshair size={15} className="text-rose-300 shrink-0" />
            <span className="text-sm font-semibold text-rose-200 flex-1">
              {t('plan.obj')}{aiModel ? ` · ${aiModel}` : ''}
            </span>
            {objActive && (
              <button onClick={stopObjective} title={t('plan.objStopTip')}
                className="text-rose-200 text-xs px-2 py-1 rounded border border-rose-500/50 bg-rose-600/30 hover:bg-rose-600/50 inline-flex items-center gap-1.5">
                <Square size={10} className="fill-current" /> {t('plan.objStop')}
              </button>
            )}
            {objActive
              ? <Loader2 size={14} className="animate-spin text-rose-300" />
              : (
                <button onClick={() => setObj(null)} className="text-gray-400 hover:text-white">
                  <X size={14} />
                </button>
              )}
          </div>
          <div className="mt-2 text-xs text-rose-100/80 space-y-1.5">
            {!obj.data && <p>{t('plan.objStarting')}</p>}
            {obj.data && (
              <>
                <p>
                  {t('plan.objIteration')} {obj.data.iteration}/{obj.data.max_actions}
                  {obj.data.stage === 'thinking' && ` · ${t('plan.objThinking')}`}
                  {obj.data.stage === 'budget_wait' && (` · ${t('plan.objBudgetWait')}`
                    + (obj.data.current && obj.data.current.wait_seconds ? ` (~${Math.ceil(obj.data.current.wait_seconds)}s)` : ''))}
                  {obj.data.stage === 'awaiting_approval' && ' · ⏳ esperando tu aprobación…'}
                </p>
                {obj.data.current && obj.data.current.command && (
                  <code className="block text-[11px] text-green-300/80 bg-black/50 rounded px-2 py-1 break-all">
                    {obj.data.current.command}
                  </code>
                )}
                {obj.data.current && obj.data.current.thought && (
                  <p className="text-gray-400 italic">{obj.data.current.thought}</p>
                )}
                <p className="text-[11px] text-gray-500">
                  {t('plan.tests')}: {obj.data.actions_executed} · {t('plan.objApprovals')}: {obj.data.approvals_granted}
                  {' · '}{t('plan.objDenied')}: {obj.data.denied}
                  {obj.data.budget && ` · cadencia: ${obj.data.budget.used_last_min}/${obj.data.budget.conn_per_min}/min`}
                </p>
              </>
            )}
            {obj.data && obj.data.status === 'done' && (
              <div className="rounded-lg border border-green-500/40 bg-green-500/10 p-2.5">
                <p className="font-bold text-green-300">✓ {t('plan.objAchieved')}</p>
                {obj.data.evidence && (
                  <p className="text-[11px] text-green-200/80 mt-1 whitespace-pre-wrap break-all">
                    {t('plan.objEvidence')}: {obj.data.evidence}
                  </p>
                )}
              </div>
            )}
            {obj.data && obj.data.status === 'halted' && (
              <div className="rounded-lg border border-red-500/50 bg-red-500/10 p-2.5">
                <p className="font-bold text-red-300">⛔ {t('plan.objHalted')}</p>
                <p className="text-[11px] text-red-200/80 mt-0.5">{obj.data.reason}</p>
              </div>
            )}
            {obj.data && (obj.data.status === 'stopped' || obj.data.status === 'error') && (
              <p className={`font-semibold ${obj.data.status === 'error' ? 'text-red-300' : 'text-amber-300'}`}>
                {obj.data.message || t('plan.objStopped')}
              </p>
            )}
            <button onClick={toggleObjAudit} className="text-[11px] text-rose-300/80 underline hover:text-white">
              {objAudit ? t('plan.objAuditHide') : t('plan.objAudit')}
            </button>
          </div>
        </div>
      )}

      {/* hilo de auditoria del objetivo */}
      {objAudit && (
        <div className="mb-6 rounded-xl border border-gray-700 bg-gray-900/80 p-4">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold text-gray-300 uppercase tracking-wide">{t('plan.objAudit')}</span>
            <button onClick={() => setObjAudit(null)} className="text-gray-500 hover:text-white"><X size={13} /></button>
          </div>
          {objAudit.length === 0 && <p className="text-xs text-gray-600">—</p>}
          <div className="max-h-96 overflow-y-auto space-y-1.5">
            {objAudit.slice().reverse().map((a, i) => (
              <div key={i} className="text-[11px] font-mono bg-black/40 rounded p-2 border border-gray-800">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="text-gray-600">{(a.ts || '').slice(11, 19)}</span>
                  <span className={objDecColor(a.decision)}>{a.decision}</span>
                  {a.tier != null && <span className="text-gray-600">T{a.tier}</span>}
                  {a.tactic && <span className="text-gray-600">{[a.tactic, a.technique].filter(Boolean).join(' ')}</span>}
                  {a.status && <span className={a.status === 'pass' ? 'text-green-500' : 'text-red-400/80'}>{a.status}</span>}
                </div>
                {a.command && <div className="text-green-300/60 truncate mt-0.5">{a.command}</div>}
                {a.note && <div className="text-gray-600 mt-0.5 whitespace-pre-wrap">{a.note}</div>}
                {a.evidence && <div className="text-green-300/80 mt-0.5 whitespace-pre-wrap">“{a.evidence}”</div>}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* oferta de reparación con IA al detectar un fallo nuevo */}
      {fixOffer && !fixProg && (
        <div className="mb-6 rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 flex flex-wrap items-center gap-3">
          <Wrench size={16} className="text-amber-400 shrink-0" />
          <div className="flex-1 min-w-[220px]">
            <p className="text-sm font-semibold text-amber-300">{t('plan.fixOfferTitle')}</p>
            <p className="text-xs text-amber-200/70 mt-0.5">
              #{fixOffer.order} {fixOffer.title} — {t('plan.fixOfferText')}
            </p>
          </div>
          <button onClick={() => startAutofix(fixOffer)}
            className="px-3 py-2 rounded-lg bg-amber-500 hover:bg-amber-400 text-black text-xs font-semibold">
            {t('plan.fixStart')}
          </button>
          <button onClick={() => { setFixDismissed((d) => [...d, fixOffer.id]); setFixOffer(null); }}
            className="px-3 py-2 rounded-lg bg-gray-800 border border-gray-700 text-xs text-gray-300 hover:text-white">
            {t('plan.fixDismiss')}
          </button>
        </div>
      )}

      {/* progreso de la reparación con IA */}
      {fixProg && (
        <div className="mb-6 rounded-xl border border-purple-500/40 bg-purple-500/10 p-4">
          <div className="flex items-center gap-2 mb-2">
            <Wrench size={15} className="text-purple-300 shrink-0" />
            <span className="text-sm font-semibold text-purple-200 flex-1">
              {t('plan.fixRunningTitle')} — #{fixProg.order} {fixProg.title}
            </span>
            {fixActive
              ? <Loader2 size={14} className="animate-spin text-purple-300" />
              : (
                <button onClick={() => setFixProg(null)} className="text-gray-400 hover:text-white">
                  <X size={14} />
                </button>
              )}
          </div>
          {fixActive && !(fixProg.data && fixProg.data.attempts && fixProg.data.attempts.length) && (
            <p className="text-xs text-purple-200/70">{t('plan.fixThinking')}</p>
          )}
          <div className="space-y-2">
            {((fixProg.data && fixProg.data.attempts) || []).map((a) => (
              <div key={a.n} className="text-xs bg-black/30 rounded-lg p-2.5 border border-purple-500/20">
                <div className="flex items-center gap-2 mb-1">
                  <span className="font-mono text-purple-300">{t('plan.fixAttempt')} {a.n}</span>
                  <StatusBadge status={a.status === 'pass' ? 'pass' : 'fail'} lang={lang} />
                  {a.returncode != null && <span className="text-gray-500 font-mono">rc={a.returncode}</span>}
                </div>
                {a.diagnosis && <p className="text-gray-300 whitespace-pre-wrap">{a.diagnosis}</p>}
                {a.error && <p className="text-red-300/70 mt-1 whitespace-pre-wrap">{a.error}</p>}
              </div>
            ))}
          </div>
          {fixProg.data && fixProg.data.status !== 'running' && (
            <p className={`text-xs mt-2 font-semibold ${fixProg.data.status === 'done' ? 'text-green-300' : 'text-amber-300'}`}>
              {fixProg.data.message}
            </p>
          )}
        </div>
      )}

      {/* consola IA: panel derecho fijo (1/4 de pantalla) — qué hace la IA, su código y la salida en vivo */}
      {panelVisible && (
        <div className={`fixed top-14 right-0 z-40 w-full sm:w-[380px] lg:w-1/4 lg:min-w-[340px] border-l-2 border-red-600/60 bg-black/95 shadow-2xl flex flex-col ${consoleOpen ? 'bottom-0' : ''}`}>
          <div className="flex items-center gap-2 px-3 py-2 border-b border-gray-800 shrink-0">
            <Terminal size={13} className="text-red-400 shrink-0" />
            <span className="text-[11px] text-gray-400 font-mono truncate flex-1">
              {streamTest ? `#${streamTest.order} · ${streamTest.title} · ${streamTest.tool}` : t('plan.aiConsole')}
            </span>
            {streamTest && <StatusBadge status={streamTest.status} lang={lang} />}
            {(aiActiveAny || (streamTest && streamTest.status === 'running'))
              ? <Loader2 size={13} className="animate-spin text-red-400 shrink-0" />
              : (
                <button onClick={closeConsole} title={t('plan.consoleClose')}
                  className="text-gray-600 hover:text-gray-300 p-0.5"><X size={14} /></button>
              )}
            <button onClick={() => setConsoleOpen(!consoleOpen)}
              className="text-gray-600 hover:text-gray-300 p-0.5">
              {consoleOpen ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
            </button>
          </div>
          {consoleOpen && (
            <>
              {aiCtx && (
                <div className="border-b border-purple-500/30 bg-purple-500/5 px-3 py-2 shrink-0">
                  <p className="text-[10px] uppercase tracking-wide text-purple-400/80">{t('plan.aiWhat')}</p>
                  <p className="text-xs text-purple-200 mt-0.5">{aiCtx.label}</p>
                  {aiCtx.command && (
                    <code className="block mt-1 text-[11px] text-green-300/90 bg-black/60 rounded px-2 py-1 break-all whitespace-pre-wrap">
                      {aiCtx.command}
                    </code>
                  )}
                  {aiCtx.thought && (
                    <p className="mt-1 text-[11px] text-gray-500 italic">{aiCtx.thought}</p>
                  )}
                </div>
              )}
              <pre ref={consoleRef}
                className="flex-1 px-3 py-3 text-[11px] leading-relaxed text-green-300 font-mono whitespace-pre-wrap overflow-y-auto">
                {streamOut || t(streamTest ? 'plan.consoleWait' : 'plan.aiIdle')}
              </pre>
            </>
          )}
        </div>
      )}
    </div>
  );
}

export default PlanDetail;