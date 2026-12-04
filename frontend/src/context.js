import { createContext, useContext } from 'react';

// En producción se usa el mismo origen que sirve la SPA; en `npm start`, el API :8000.
const devApi = `${window.location.protocol}//${window.location.hostname}:8000`;
export const API_BASE = process.env.REACT_APP_API_BASE || (window.location.port === '3000' ? devApi : '');

export const AppContext = createContext({ lang: 'es', apiBase: API_BASE });

export const useApp = () => useContext(AppContext);
