import React, { useState } from 'react';
import { BrowserRouter as Router, Routes, Route, Link, useLocation } from 'react-router-dom';
import {
  BarChart3, Boxes, ChevronRight, ClipboardList, Globe, Menu, Settings, Shield, X, Zap, AlertTriangle,
} from 'lucide-react';
import { AppContext, API_BASE } from './context';
import { useTranslation } from './i18n/translations';
import { AIEngineChip } from './components';
import Copilot from './Copilot';
import Plans from './pages/Plans';
import PlanDetail from './pages/PlanDetail';
import Artefacts from './pages/Artifacts';
import Results from './pages/Results';
import SettingsPage from './pages/Settings';

function Sidebar({ isOpen, onClose, lang }) {
  const { t } = useTranslation(lang);
  const location = useLocation();
  const navItems = [
    { path: '/', icon: ClipboardList, label: t('nav.plans') },
    { path: '/artifacts', icon: Boxes, label: t('nav.artifacts') },
    { path: '/results', icon: BarChart3, label: t('nav.results') },
    { path: '/settings', icon: Settings, label: t('nav.settings') },
  ];

  return (
    <>
      {isOpen && <div className="fixed inset-0 bg-black bg-opacity-50 z-20 lg:hidden" onClick={onClose} />}
      <aside className={`fixed left-0 top-0 h-full w-64 bg-gray-900 border-r border-red-900/30 z-30 transform transition-transform duration-300 ease-in-out ${isOpen ? 'translate-x-0' : '-translate-x-full lg:translate-x-0'}`}>
        <div className="flex items-center justify-between p-4 border-b border-red-900/30">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 bg-red-600 rounded-lg flex items-center justify-center">
              <Shield size={18} className="text-white" />
            </div>
            <div>
              <span className="text-white font-bold text-sm">RedTeam</span>
              <span className="text-red-500 font-bold text-sm"> Plan</span>
            </div>
          </div>
          <button onClick={onClose} className="lg:hidden text-gray-400 hover:text-white"><X size={20} /></button>
        </div>

        <div className="mx-3 mt-3 p-2 bg-red-950/50 border border-red-800/50 rounded-lg">
          <div className="flex items-center gap-1.5">
            <AlertTriangle size={12} className="text-red-400" />
            <span className="text-red-400 text-xs font-medium">AUTHORIZED USE ONLY</span>
          </div>
        </div>

        <nav className="p-3 mt-2 space-y-1">
          {navItems.map(({ path, icon: Icon, label }) => {
            const isActive = path === '/' ? location.pathname === '/' : location.pathname.startsWith(path);
            return (
              <Link
                key={path}
                to={path}
                onClick={onClose}
                className={`flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-all duration-200 group ${isActive ? 'bg-red-600/20 text-red-400 border border-red-600/30' : 'text-gray-400 hover:text-white hover:bg-gray-8 00'.replace('8 00', '800')}`}
              >
                <Icon size={18} className={isActive ? 'text-red-400' : 'text-gray-500 group-hover:text-gray-300'} />
                <span>{label}</span>
                {isActive && <ChevronRight size={14} className="ml-auto text-red-400" />}
              </Link>
            );
          })}
        </nav>

        <div className="absolute bottom-0 left-0 right-0 p-3 border-t border-gray-800">
          <div className="flex items-center gap-2 px-3 py-2 text-xs text-gray-500">
            <Zap size={12} className="text-green-500" />
            <span>Powered by Claude AI (opcional)</span>
          </div>
        </div>
      </aside>
    </>
  );
}

function Header({ onMenuToggle, lang, onLangToggle }) {
  const { t } = useTranslation(lang);
  return (
    <header className="fixed top-0 right-0 left-0 lg:left-64 h-14 bg-gray-900 border-b border-gray-800 z-10 flex items-center justify-between px-4">
      <button onClick={onMenuToggle} className="lg:hidden text-gray-400 hover:text-white"><Menu size={22} /></button>
      <div className="flex items-center gap-2 ml-auto">
        <button onClick={onLangToggle} className="flex items-center gap-1.5 px-3 py-1.5 bg-gray-800 hover:bg-gray-700 rounded-lg text-sm text-gray-300 hover:text-white transition-colors">
          <Globe size={14} />
          <span className="font-medium">{lang === 'es' ? 'ES' : 'EN'}</span>
        </button>
        <AIEngineChip t={t} />
        <div className="flex items-center gap-1.5 px-3 py-1.5 bg-gray-800 rounded-lg">
          <div className="w-2 h-2 bg-green-500 rounded-full animate-pulse" />
          <span className="text-xs text-gray-400">API :8000</span>
        </div>
      </div>
    </header>
  );
}

function App() {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [lang, setLang] = useState('es');
  const toggleLang = () => setLang((l) => (l === 'es' ? 'en' : 'es'));

  return (
    <AppContext.Provider value={{ lang, apiBase: API_BASE }}>
      <Router>
        <div className="min-h-screen bg-gray-950 text-white">
          <Sidebar isOpen={sidebarOpen} onClose={() => setSidebarOpen(false)} lang={lang} />
          <Header onMenuToggle={() => setSidebarOpen(true)} lang={lang} onLangToggle={toggleLang} />
          <main className="lg:ml-64 pt-14 min-h-screen">
            <div className="p-4 lg:p-6">
              <Routes>
                <Route path="/" element={<Plans />} />
                <Route path="/plans/:id" element={<PlanDetail />} />
                <Route path="/artifacts" element={<Artefacts />} />
                <Route path="/results" element={<Results />} />
                <Route path="/settings" element={<SettingsPage />} />
              </Routes>
            </div>
          </main>
          <Copilot />
        </div>
      </Router>
    </AppContext.Provider>
  );
}

export default App;
