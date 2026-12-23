import React, { useEffect, useState } from 'react';
import { Terminal } from 'lucide-react';
import { useApp } from './context';
import { useTranslation } from './i18n/translations';

const BADGES = {
  draft: 'bg-gray-700/60 text-gray-300 border-gray-600',
  running: 'bg-amber-500/15 text-amber-400 border-amber-500/40',
  completed: 'bg-green-500/15 text-green-400 border-green-500/40',
  pending: 'bg-gray-800/80 text-gray-400 border-gray-700',
  pass: 'bg-green-500/15 text-green-400 border-green-500/40',
  fail: 'bg-red-500/15 text-red-400 border-red-500/40',
  stopped: 'bg-gray-500/25 text-gray-300 border-gray-400/50',
};

export function StatusBadge({ status, lang }) {
  const { t } = useTranslation(lang);
  const cls = BADGES[status] || BADGES.pending;
  return (
    <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-[11px] font-semibold uppercase tracking-wide ${cls}`}>
      {t(`status.${status}`)}
    </span>
  );
}

export function ProgressBar({ passed = 0, failed = 0, total = 0, label = '' }) {
  const pct = total ? Math.round(((passed + failed) / total) * 100) : 0;
  return (
    <div>
      <div className="flex justify-between text-xs text-gray-500 mb-1">
        <span>{label}</span>
        <span>{passed}/{total} · {pct}%</span>
      </div>
      <div className="h-2 w-full rounded-full bg-gray-800 overflow-hidden flex">
        <div className="h-full bg-green-500 transition-all duration-500" style={{ width: `${total ? (passed / total) * 100 : 0}%` }} />
        <div className="h-full bg-red-500 transition-all duration-500" style={{ width: `${total ? (failed / total) * 100 : 0}%` }} />
      </div>
    </div>
  );
}

export function ErrorNote({ message }) {
  if (!message) return null;
  return (
    <div className="mb-4 px-4 py-3 rounded-lg bg-red-950/60 border border-red-800/60 text-red-300 text-sm">
      {message}
    </div>
  );
}

export function Chip({ children, tone = 'gray' }) {
  const tones = {
    gray: 'bg-gray-800 border-gray-700 text-gray-400',
    red: 'bg-red-600/15 border-red-600/40 text-red-300',
    purple: 'bg-purple-600/15 border-purple-600/40 text-purple-300',
    green: 'bg-green-600/15 border-green-600/40 text-green-300',
    amber: 'bg-amber-500/15 border-amber-500/40 text-amber-300',
  };
  return (
    <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-[11px] font-medium ${tones[tone] || tones.gray}`}>
      {children}
    </span>
  );
}

export function PageHeader({ icon: Icon, title, subtitle, actions }) {
  return (
    <div className="flex items-start justify-between gap-4 mb-6">
      <div className="flex items-center gap-3">
        {Icon && (
          <div className="w-10 h-10 rounded-lg bg-red-600/20 border border-red-600/30 flex items-center justify-center">
            <Icon size={20} className="text-red-400" />
          </div>
        )}
        <div>
          <h1 className="text-xl font-bold">{title}</h1>
          {subtitle && <p className="text-sm text-gray-500">{subtitle}</p>}
        </div>
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

// Mini-renderizador Markdown compartido (títulos, listas y negritas), sin dependencias.
function MdLine({ line }) {
  const parts = line.split(/\*\*(.+?)\*\*/g);
  return <p className="whitespace-pre-wrap">{parts.map((part, i) => (i % 2 === 1 ? <strong key={i}>{part}</strong> : part))}</p>;
}

export function Markdown({ text = '' }) {
  return (
    <div className="space-y-1">
      {String(text).split('\n').map((line, i) => {
        if (line.startsWith('### ') || line.startsWith('## ')) {
          return <p key={i} className="font-bold text-sm mt-2">{line.replace(/^#+\s/, '')}</p>;
        }
        if (line.startsWith('- ')) {
          return <div key={i} className="flex gap-2"><span className="text-gray-600">•</span><div className="flex-1"><MdLine line={line.slice(2)} /></div></div>;
        }
        if (/^\d+\.\s/.test(line)) {
          return <div key={i} className="flex gap-2"><span className="text-red-400 font-bold">{line.match(/^\d+/)[0]}.</span><div className="flex-1"><MdLine line={line.replace(/^\d+\.\s*/, '')} /></div></div>;
        }
        if (line.trim() === '') return <div key={i} className="h-1" />;
        return <MdLine key={i} line={line} />;
      })}
    </div>
  );
}

export function AIEngineChip({ t }) {
  const { apiBase } = useApp();
  const [info, setInfo] = useState(null);
  useEffect(() => {
    let cancelled = false;
    const load = () => fetch(`${apiBase}/api/settings/ai`)
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => { if (!cancelled) setInfo(j ?? { ai_available: false, provider: '-', model: '-' }); })
      .catch(() => { if (!cancelled) setInfo({ ai_available: false, provider: '-', model: '-' }); });
    load();
    const interval = setInterval(load, 30000);
    window.addEventListener('focus', load);
    return () => { cancelled = true; clearInterval(interval); window.removeEventListener('focus', load); };
  }, [apiBase]);
  if (!info) return null;
  const label = info.ai_available ? t('header.aiOn') : t('header.aiOff');
  const fullModel = info.model || '';
  const shortModel = fullModel.split('/').pop().replace(/\.gguf$/i, '');
  const model = shortModel ? ` · ${shortModel.length > 24 ? `${shortModel.slice(0, 24)}…` : shortModel}` : '';
  return (
    <Chip tone={info.ai_available ? 'green' : 'red'} title={`${t('header.aiEngine')}: ${label} · ${fullModel}`}>
      <Terminal size={11} /> {label}{model}
    </Chip>
  );
}
