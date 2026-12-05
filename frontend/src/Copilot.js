import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  ArrowRight, Bot, Check, ChevronDown, Loader2, Maximize2, MessageCircle, Move, RotateCcw, Send,
  Sparkles, Wand2, X,
} from 'lucide-react';
import { useApp } from './context';
import { useTranslation } from './i18n/translations';
import { Markdown } from './components';

const STORAGE_KEY = 'redteam-plan:copilot:v1';
const GEOMETRY_KEY = `${STORAGE_KEY}:geometry`;
const PANEL_MARGIN = 12;
const DEFAULT_WIDTH = 400;
const DEFAULT_HEIGHT = 640;
const FILL_EVENT = 'redteam:copilot:fill';
const REFRESH_EVENT = 'redteam:copilot:refresh';
const PLAN_FILL_KEYS = ['name', 'target', 'scope', 'methodology', 'depth', 'profile', 'use_ai',
  'objective', 'roeScope', 'roeTiers', 'roeTimeout', 'roeConn', 'roeGap', 'roeWindow'];

function viewportSize() {
  return { width: window.innerWidth || 1024, height: window.innerHeight || 768 };
}

function constrainGeometry(geometry, viewport = viewportSize()) {
  const maxWidth = Math.max(180, viewport.width - (PANEL_MARGIN * 2));
  const maxHeight = Math.max(180, viewport.height - (PANEL_MARGIN * 2));
  const minWidth = Math.min(320, maxWidth);
  const minHeight = Math.min(340, maxHeight);
  const width = Math.min(maxWidth, Math.max(minWidth, Number(geometry.width) || DEFAULT_WIDTH));
  const height = Math.min(maxHeight, Math.max(minHeight, Number(geometry.height) || DEFAULT_HEIGHT));
  const maxX = Math.max(PANEL_MARGIN, viewport.width - width - PANEL_MARGIN);
  const maxY = Math.max(PANEL_MARGIN, viewport.height - height - PANEL_MARGIN);
  return {
    x: Math.round(Math.min(maxX, Math.max(PANEL_MARGIN, Number(geometry.x) || 0))),
    y: Math.round(Math.min(maxY, Math.max(PANEL_MARGIN, Number(geometry.y) || 0))),
    width: Math.round(width),
    height: Math.round(height),
  };
}

function constrainResize(geometry, viewport = viewportSize()) {
  const width = Math.min(Number(geometry.width) || DEFAULT_WIDTH, viewport.width - geometry.x - PANEL_MARGIN);
  const height = Math.min(Number(geometry.height) || DEFAULT_HEIGHT, viewport.height - geometry.y - PANEL_MARGIN);
  return constrainGeometry({ ...geometry, width, height }, viewport);
}

function defaultGeometry() {
  const viewport = viewportSize();
  const width = Math.min(DEFAULT_WIDTH, viewport.width - (PANEL_MARGIN * 2));
  const height = Math.min(DEFAULT_HEIGHT, Math.max(280, viewport.height - 100));
  return constrainGeometry({
    x: viewport.width - width - (viewport.width >= 640 ? 20 : PANEL_MARGIN),
    y: 80, width, height,
  }, viewport);
}

function readGeometry() {
  try {
    const saved = JSON.parse(window.localStorage.getItem(GEOMETRY_KEY) || 'null');
    return saved && typeof saved === 'object' ? saved : null;
  } catch (err) {
    return null;
  }
}

function initialGeometry() {
  return constrainGeometry(readGeometry() || defaultGeometry());
}

function readHistory() {
  try {
    const saved = JSON.parse(window.localStorage.getItem(STORAGE_KEY) || '[]');
    if (!Array.isArray(saved)) return [];
    return saved.filter((m) => m && ['user', 'assistant'].includes(m.role) && typeof m.content === 'string')
      .slice(-40);
  } catch (err) {
    return [];
  }
}

function routePlanId(location) {
  const match = location.pathname.match(/^\/plans\/(\d+)/);
  if (match) return match[1];
  const queryId = new URLSearchParams(location.search).get('plan');
  return queryId && /^\d+$/.test(queryId) ? queryId : '';
}

function pageKey(pathname) {
  if (pathname.startsWith('/plans/')) return 'plan';
  if (pathname.startsWith('/artifacts')) return 'artifacts';
  if (pathname.startsWith('/results')) return 'results';
  if (pathname.startsWith('/settings')) return 'settings';
  return 'plans';
}

export default function Copilot() {
  const { lang, apiBase } = useApp();
  const { t } = useTranslation(lang);
  const location = useLocation();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [geometry, setGeometry] = useState(initialGeometry);
  const [messages, setMessages] = useState(readHistory);
  const [plans, setPlans] = useState([]);
  const [selectedPlanId, setSelectedPlanId] = useState(() => routePlanId(window.location));
  const [input, setInput] = useState('');
  const [thinking, setThinking] = useState(false);
  const [mode, setMode] = useState('');
  const [suggestions, setSuggestions] = useState([]);
  const [applyingFill, setApplyingFill] = useState(null); // id del mensaje cuyo relleno se aplica
  const endRef = useRef(null);
  const inputRef = useRef(null);
  const panelRef = useRef(null);
  const dragRef = useRef(null);
  const resizeRef = useRef(null);
  const currentPage = pageKey(location.pathname);

  const welcome = useCallback(() => ({
    id: 'welcome', role: 'assistant', content: t('copilot.welcome'), actions: [], welcome: true,
  }), [t]);

  useEffect(() => {
    if (messages.length === 0) setMessages([welcome()]);
  }, [messages.length, welcome]);

  useEffect(() => {
    try {
      if (messages.length) window.localStorage.setItem(STORAGE_KEY, JSON.stringify(messages.slice(-40)));
      else window.localStorage.removeItem(STORAGE_KEY);
    } catch (err) { /* El chat sigue funcionando si el navegador bloquea localStorage. */ }
  }, [messages]);

  useEffect(() => {
    try {
      window.localStorage.setItem(GEOMETRY_KEY, JSON.stringify(geometry));
    } catch (err) { /* La ventana sigue siendo usable si localStorage está bloqueado. */ }
  }, [geometry]);

  useEffect(() => {
    const keepInViewport = () => setGeometry((current) => constrainGeometry(current));
    window.addEventListener('resize', keepInViewport);
    return () => window.removeEventListener('resize', keepInViewport);
  }, []);

  useEffect(() => {
    const fromRoute = routePlanId(location);
    if (fromRoute) setSelectedPlanId(fromRoute);
    else if (location.pathname === '/results' || location.pathname === '/artifacts') setSelectedPlanId('');
    setSuggestions([]);
  }, [location.pathname, location.search]);

  useEffect(() => {
    if (!open) return undefined;
    let cancelled = false;
    fetch(`${apiBase}/api/plans`).then((r) => (r.ok ? r.json() : []))
      .then((items) => { if (!cancelled) setPlans(Array.isArray(items) ? items : []); })
      .catch(() => { if (!cancelled) setPlans([]); });
    const focusTimer = setTimeout(() => inputRef.current && inputRef.current.focus(), 100);
    return () => { cancelled = true; clearTimeout(focusTimer); };
  }, [open, apiBase]);

  useEffect(() => {
    const toggle = (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setOpen((value) => !value);
      }
      if (event.key === 'Escape') setOpen(false);
    };
    const externalOpen = (event) => {
      setOpen(true);
      if (event.detail && event.detail.message) setInput(event.detail.message);
    };
    window.addEventListener('keydown', toggle);
    window.addEventListener('redteam:copilot', externalOpen);
    return () => {
      window.removeEventListener('keydown', toggle);
      window.removeEventListener('redteam:copilot', externalOpen);
    };
  }, []);

  useEffect(() => {
    if (open && endRef.current) endRef.current.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [messages, thinking, open]);

  const startDrag = (event) => {
    if (event.button !== 0 || event.target.closest('button') || !panelRef.current) return;
    event.preventDefault();
    const rect = panelRef.current.getBoundingClientRect();
    dragRef.current = {
      pointerId: event.pointerId, startX: event.clientX, startY: event.clientY,
      x: rect.left, y: rect.top,
    };
    event.currentTarget.setPointerCapture(event.pointerId);
  };

  const moveDrag = (event) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    setGeometry((current) => constrainGeometry({
      ...current,
      x: drag.x + event.clientX - drag.startX,
      y: drag.y + event.clientY - drag.startY,
    }));
  };

  const endDrag = (event) => {
    if (!dragRef.current || dragRef.current.pointerId !== event.pointerId) return;
    dragRef.current = null;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
  };

  const startResize = (event) => {
    if (event.button !== 0 || !panelRef.current) return;
    event.preventDefault();
    event.stopPropagation();
    const rect = panelRef.current.getBoundingClientRect();
    resizeRef.current = {
      pointerId: event.pointerId, startX: event.clientX, startY: event.clientY,
      width: rect.width, height: rect.height,
    };
    event.currentTarget.setPointerCapture(event.pointerId);
  };

  const moveResize = (event) => {
    const resize = resizeRef.current;
    if (!resize || resize.pointerId !== event.pointerId) return;
    setGeometry((current) => constrainResize({
      ...current,
      width: resize.width + event.clientX - resize.startX,
      height: resize.height + event.clientY - resize.startY,
    }));
  };

  const endResize = (event) => {
    if (!resizeRef.current || resizeRef.current.pointerId !== event.pointerId) return;
    resizeRef.current = null;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
  };

  const resizeBy = (widthDelta, heightDelta) => {
    setGeometry((current) => constrainResize({
      ...current, width: current.width + widthDelta, height: current.height + heightDelta,
    }));
  };

  const resetLayout = () => setGeometry(defaultGeometry());

  // --- relleno de campos propuesto por el copiloto (plan y pruebas/artefactos) ---
  const applyPlanFill = (fills) => {
    if (!fills || !fills.plan) return;
    const detail = {};
    PLAN_FILL_KEYS.forEach((key) => { if (key in fills.plan) detail[key] = fills.plan[key]; });
    if (!Object.keys(detail).length) return;
    const dispatch = () => window.dispatchEvent(new CustomEvent(FILL_EVENT, { detail }));
    if (currentPage === 'plans') dispatch();
    else { navigate('/'); window.setTimeout(dispatch, 450); }
  };

  const applyOneTestFill = async (entry) => {
    try {
      if (entry.command != null || entry.title) {
        const body = {};
        if (entry.command != null) body.command = entry.command;
        if (entry.title) body.title = entry.title;
        const res = await fetch(`${apiBase}/api/tests/${entry.test_id}`, {
          method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
        });
        if (!res.ok) return false;
      }
      if (entry.artifact_type) {
        const res = await fetch(`${apiBase}/api/tests/${entry.test_id}/regenerate`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ artifact_type: entry.artifact_type, use_ai: false }),
        });
        if (!res.ok) return false;
      }
      return true;
    } catch (err) {
      return false;
    }
  };

  const applyTestFills = async (message) => {
    const fills = message && message.fills;
    if (!fills || !Array.isArray(fills.tests) || !fills.tests.length || applyingFill) return;
    setApplyingFill(message.id);
    const results = await Promise.all(fills.tests.map((entry) => applyOneTestFill(entry)));
    const ok = results.every(Boolean);
    setApplyingFill(null);
    setMessages((items) => items.map((m) => (m.id === message.id && m.fills
      ? { ...m, fills: { ...m.fills, applied: ok } } : m)));
    if (!ok) {
      setMessages((items) => [...items, {
        id: `f-${Date.now()}`, role: 'assistant', error: true, content: t('copilot.fillError'),
      }]);
      return;
    }
    const dispatch = () => window.dispatchEvent(new CustomEvent(REFRESH_EVENT));
    if (currentPage === 'plan') dispatch();
    else if (fills.plan_id) { navigate(`/plans/${fills.plan_id}`); window.setTimeout(dispatch, 450); }
  };

  const send = async (preset = '') => {
    const content = String(preset || input).trim();
    if (!content || thinking) return;
    const previous = messages.filter((m) => !m.error && !m.welcome).slice(-10)
      .map((m) => ({ role: m.role, content: m.content.slice(0, 4000) }));
    const userMessage = { id: `u-${Date.now()}`, role: 'user', content };
    setMessages((items) => [...items, userMessage]);
    setInput('');
    setThinking(true);
    try {
      const res = await fetch(`${apiBase}/api/copilot/chat`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message: content, page: location.pathname,
          plan_id: selectedPlanId ? Number(selectedPlanId) : null,
          language: lang, history: previous,
        }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.detail || t('common.error'));
      const actions = Array.isArray(out.actions) ? out.actions.filter((a) => a && typeof a.path === 'string' && a.path.startsWith('/')) : [];
      const fills = (out.fills && (out.fills.plan || (Array.isArray(out.fills.tests) && out.fills.tests.length)))
        ? out.fills : null;
      setMessages((items) => [...items, {
        id: `a-${Date.now()}`, role: 'assistant', content: out.reply, actions, fills,
      }]);
      setMode(out.mode || 'local');
      setSuggestions(Array.isArray(out.suggestions) ? out.suggestions.slice(0, 3) : []);
    } catch (err) {
      setMessages((items) => [...items, {
        id: `e-${Date.now()}`, role: 'assistant', error: true,
        content: err.message || t('common.apiError'),
      }]);
    } finally {
      setThinking(false);
    }
  };

  const clear = () => {
    setMessages([welcome()]);
    setMode('');
    setSuggestions([]);
    setInput('');
  };

  const choosePlan = (value) => {
    setSelectedPlanId(value);
    setSuggestions([]);
    if (location.pathname.startsWith('/plans/')) navigate(value ? `/plans/${value}` : '/');
    else if (location.pathname === '/results') navigate(value ? `/results?plan=${value}` : '/results');
    else if (location.pathname === '/artifacts') navigate(value ? `/artifacts?plan=${value}` : '/artifacts');
  };

  const openAction = (action) => {
    if (action.path && action.path.startsWith('/')) navigate(action.path);
  };

  const quickPrompts = suggestions.length ? suggestions : (selectedPlanId
    ? [t('copilot.quickSummary'), t('copilot.quickNext'), t('copilot.quickFailures')]
    : currentPage === 'settings'
      ? [t('copilot.quickConfig'), t('copilot.quickRaptor')]
      : [t('copilot.quickGeneral'), t('copilot.quickAttention'), t('copilot.quickCreate')]);

  if (!open) {
    return (
      <button type="button" onClick={() => setOpen(true)}
        className="fixed bottom-5 right-5 z-40 flex items-center gap-2 rounded-full border border-purple-400/40 bg-purple-600 px-4 py-3 text-sm font-semibold text-white shadow-2xl shadow-purple-950/50 transition hover:scale-105 hover:bg-purple-500"
        aria-label={t('copilot.open')} title={`${t('copilot.open')} · Ctrl+K`}>
        <MessageCircle size={19} />
        <span>{t('copilot.title')}</span>
        <Sparkles size={14} className="text-purple-200" />
      </button>
    );
  }

  return (
    <section ref={panelRef} role="dialog" aria-modal="false" aria-label={t('copilot.title')}
      style={{ left: geometry.x, top: geometry.y, width: geometry.width, height: geometry.height }}
      className="fixed z-50 flex min-w-0 max-w-[calc(100vw-1.5rem)] max-h-[calc(100vh-1.5rem)] flex-col overflow-hidden rounded-2xl border border-purple-500/30 bg-gray-950 shadow-2xl shadow-black/70">
      <header onPointerDown={startDrag} onPointerMove={moveDrag} onPointerUp={endDrag} onPointerCancel={endDrag}
        title={t('copilot.layoutHint')}
        className="flex shrink-0 cursor-move select-none touch-none items-center gap-3 border-b border-purple-500/20 bg-gradient-to-r from-purple-950/70 to-gray-900 p-3">
        <div className="relative flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-purple-400/30 bg-purple-600/20">
          <Bot size={21} className="text-purple-300" />
          <span className="absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full border-2 border-gray-900 bg-green-400" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <Move size={13} className="shrink-0 text-purple-300/70" aria-hidden="true" />
            <h2 className="truncate text-sm font-bold">{t('copilot.title')}</h2>
            {mode && <span className="rounded border border-gray-700 bg-gray-800 px-1.5 py-0.5 text-[9px] uppercase text-gray-400">
              {mode === 'ai' ? t('copilot.ai') : t('copilot.local')}
            </span>}
          </div>
          <p className="truncate text-[11px] text-gray-500">{t('copilot.subtitle')}</p>
          <p className="truncate text-[10px] text-gray-600">{t('copilot.layoutHint')}</p>
        </div>
        <button type="button" onClick={resetLayout} title={t('copilot.resetLayout')} aria-label={t('copilot.resetLayout')}
          className="shrink-0 rounded-lg p-2 text-gray-500 hover:bg-gray-800 hover:text-white"><Maximize2 size={14} /></button>
        <button type="button" onClick={clear} title={t('copilot.clear')} aria-label={t('copilot.clear')}
          className="shrink-0 rounded-lg p-2 text-gray-500 hover:bg-gray-800 hover:text-white"><RotateCcw size={15} /></button>
        <button type="button" onClick={() => setOpen(false)} title={t('copilot.close')} aria-label={t('copilot.close')}
          className="shrink-0 rounded-lg p-2 text-gray-500 hover:bg-gray-800 hover:text-white"><X size={17} /></button>
      </header>

      <div className="shrink-0 space-y-2 border-b border-gray-800 bg-gray-900/70 px-3 py-2.5">
        <div className="flex items-center justify-between gap-2 text-[10px] uppercase tracking-wide text-gray-500">
          <span>{t(`copilot.page.${currentPage}`)}</span><span>{t('copilot.context')}</span>
        </div>
        <div className="relative">
          <select value={selectedPlanId} onChange={(e) => choosePlan(e.target.value)}
            className="w-full appearance-none rounded-lg border border-gray-700 bg-gray-800 px-3 py-2 pr-8 text-xs text-gray-200 focus:border-purple-500 focus:outline-none"
            aria-label={t('copilot.selectPlan')}>
            <option value="">{t('copilot.general')}</option>
            {plans.map((plan) => <option key={plan.id} value={plan.id}>#{plan.id} · {plan.name}</option>)}
          </select>
          <ChevronDown size={14} className="pointer-events-none absolute right-2.5 top-2.5 text-gray-500" />
        </div>
      </div>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-3">
        {messages.map((message, index) => (
          <div key={message.id || index} className={message.role === 'user' ? 'flex justify-end' : 'flex gap-2'}>
            {message.role === 'assistant' && <div className="mt-1 flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-purple-600/15"><Bot size={13} className="text-purple-300" /></div>}
            <div className={message.role === 'user'
              ? 'max-w-[88%] rounded-xl rounded-br-sm border border-red-500/30 bg-red-600/15 px-3 py-2'
              : `min-w-0 flex-1 rounded-xl rounded-bl-sm border px-3 py-2 ${message.error ? 'border-red-800 bg-red-950/40 text-red-300' : 'border-gray-800 bg-gray-900 text-gray-200'}`}>
              <div className="text-[13px] leading-relaxed"><Markdown text={message.content} /></div>
              {message.actions && message.actions.length > 0 && (
                <div className="mt-3 flex flex-wrap gap-1.5 border-t border-gray-800 pt-2.5">
                  {message.actions.map((action, actionIndex) => (
                    <button type="button" key={`${action.path}-${actionIndex}`} onClick={() => openAction(action)}
                      className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1.5 text-[11px] font-medium transition ${action.kind === 'primary' ? 'border-purple-500/40 bg-purple-600/20 text-purple-200 hover:bg-purple-600/30' : 'border-gray-700 bg-gray-800 text-gray-300 hover:text-white'}`}>
                      {action.label}<ArrowRight size={11} />
                    </button>
                  ))}
                </div>
              )}
              {message.fills && (message.fills.plan || (Array.isArray(message.fills.tests) && message.fills.tests.length > 0)) && (
                <div className="mt-3 flex flex-wrap gap-1.5 border-t border-gray-800 pt-2.5">
                  {message.fills.plan && (
                    <button type="button" onClick={() => applyPlanFill(message.fills)} title={t('copilot.fillPlan')}
                      className="inline-flex items-center gap-1 rounded-lg border border-purple-500/40 bg-purple-600/20 px-2 py-1.5 text-[11px] font-medium text-purple-200 transition hover:bg-purple-600/30">
                      <Wand2 size={11} />{t('copilot.fillPlan')}
                    </button>
                  )}
                  {Array.isArray(message.fills.tests) && message.fills.tests.length > 0 && (
                    <button type="button" onClick={() => applyTestFills(message)} title={t('copilot.fillTests')}
                      disabled={applyingFill === message.id || !!message.fills.applied}
                      className="inline-flex items-center gap-1 rounded-lg border border-purple-500/40 bg-purple-600/20 px-2 py-1.5 text-[11px] font-medium text-purple-200 transition hover:bg-purple-600/30 disabled:cursor-not-allowed disabled:opacity-40">
                      {message.fills.applied ? <Check size={11} />
                        : (applyingFill === message.id ? <Loader2 size={11} className="animate-spin" /> : <Wand2 size={11} />)}
                      {message.fills.applied
                        ? t('copilot.filled')
                        : `${t('copilot.fillTests')} (${message.fills.tests.length})`}
                    </button>
                  )}
                </div>
              )}
            </div>
          </div>
        ))}
        {thinking && <div className="flex items-center gap-2 pl-8 text-xs text-gray-500"><Loader2 size={14} className="animate-spin text-purple-400" />{t('copilot.thinking')}</div>}
        <div ref={endRef} />
      </div>

      <div className="shrink-0 border-t border-gray-800 bg-gray-900/70 p-3">
        <div className="mb-2 flex gap-1.5 overflow-x-auto pb-1">
          {quickPrompts.map((prompt) => (
            <button type="button" key={prompt} onClick={() => send(prompt)} disabled={thinking}
              className="whitespace-nowrap rounded-full border border-purple-500/20 bg-purple-500/5 px-2.5 py-1 text-[10px] text-purple-200/80 hover:border-purple-400/40 hover:text-purple-100 disabled:opacity-40">
              {prompt}
            </button>
          ))}
        </div>
        <form onSubmit={(event) => { event.preventDefault(); send(); }} className="flex items-end gap-2">
          <textarea ref={inputRef} rows="2" maxLength="4000" value={input}
            onChange={(event) => setInput(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault(); send();
              }
            }}
            placeholder={t('copilot.placeholder')} aria-label={t('copilot.placeholder')}
            className="max-h-32 min-h-[44px] flex-1 resize-none rounded-xl border border-gray-700 bg-gray-800 px-3 py-2.5 text-sm text-gray-200 placeholder-gray-600 focus:border-purple-500 focus:outline-none" />
          <button type="submit" disabled={thinking || !input.trim()} aria-label={t('copilot.send')} title={t('copilot.send')}
            className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-purple-600 text-white transition hover:bg-purple-500 disabled:cursor-not-allowed disabled:opacity-40">
            {thinking ? <Loader2 size={17} className="animate-spin" /> : <Send size={17} />}
          </button>
        </form>
        <div className="mt-2 flex items-center justify-between gap-2 text-[9px] text-gray-600">
          <span>{t('copilot.privacy')}</span><span className="shrink-0 pr-4">Ctrl+K</span>
        </div>
      </div>

      <button type="button" aria-label={t('copilot.resize')} title={t('copilot.resize')}
        onPointerDown={startResize} onPointerMove={moveResize} onPointerUp={endResize} onPointerCancel={endResize}
        onKeyDown={(event) => {
          const deltas = { ArrowRight: [16, 0], ArrowLeft: [-16, 0], ArrowDown: [0, 16], ArrowUp: [0, -16] };
          if (!deltas[event.key]) return;
          event.preventDefault();
          resizeBy(...deltas[event.key]);
        }}
        className="absolute bottom-0 right-0 z-10 flex h-6 w-6 cursor-nwse-resize touch-none items-end justify-end rounded-br-2xl p-1 text-purple-300/70 hover:text-purple-200 focus:outline-none focus:ring-1 focus:ring-purple-400">
        <span className="h-3 w-3 rounded-br-sm border-b-2 border-r-2 border-current" aria-hidden="true" />
      </button>
    </section>
  );
}
