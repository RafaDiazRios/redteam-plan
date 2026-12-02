import { createContext, useContext } from 'react';

export const API_BASE = 'http://localhost:8000';

export const AppContext = createContext({ lang: 'es', apiBase: API_BASE });

export const useApp = () => useContext(AppContext);
