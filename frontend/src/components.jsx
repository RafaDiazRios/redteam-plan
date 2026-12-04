import React, { useEffect, useState } from 'react';
import { Terminal } from 'lucide-react';
import { useTranslation } from './i18n/translations';

const BADGES = {
  draft: 'bg-gray-700/60 text-gray-300 border-gray-600',
  running: 'bg-amber-500/15 text-amber-400 border-amber-500/40',
  completed: 'bg-green-500/15 text-green-400 border-green-500/40',
  pending: 'bg-gray-800/80 text-gray-400 border-gray-700',
  pass: 'bg-green-500/15 text-green-400 border-green-500/40',
  fail: 'bg-red-500/15 text-red-400 border-red-500/40',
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

export function AIEngineChip({ t }) {
  const [info, setInfo] = useState(null);
  useEffect(() => {
    let cancelled = false;
    fetch('http://localhost:8000/api/settings/ai')
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => {
        if (!cancelled) setInfo(j ?? { ai_available: false, provider: '-', model: '-' });
      })
      .catch(() => {
        if (!cancelled) setInfo({ ai_available: false, provider: '-', model: '-' });
      });
    return () => { cancelled = true; };
  }, []);
  if (!info) return null;
  const label = info.ai_available ? t('header.aiOn') : t('header.aiOff');
  const model = info.model ? ` · ${info.model}` : '';
  return (
    <Chip tone={info.ai_available ? 'green' : 'red'} title={`${t('header.aiEngine')}: ${label}${model}`}>
      <Terminal size={11} /> {label}{model}
    </Chip>
  );
}
