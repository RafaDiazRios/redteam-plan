"""Stealth Budget — el sigilo se CUMPLE en codigo, no se le pide al modelo.

Controla la cadencia real de las acciones que lanza el modo Objetivo:
  - techo de acciones de red por minuto (ventana deslizante de 60 s)
  - pausa minima entre acciones
  - ventana horaria permitida (hora local; admite vuelta de medianoche)

`wait_seconds()` dice cuanto hay que esperar antes de la proxima accion; el
servicio duerme ese tiempo en vez de ejecutar. El modelo no puede saltarselo.
"""
import time
from collections import deque
from datetime import datetime, timedelta

DEFAULTS = {
    "conn_per_min": 24,      # techo de acciones de red por minuto Ventana deslizante
    "min_gap_s": 2.0,        # pausa minima entre acciones
    "window_start": "",      # "HH:MM" (vacio = sin limite de inicio)
    "window_end": "",        # "HH:MM" (vacio = sin limite de fin)
}

_MAX_WAIT = 6 * 3600.0       # nunca esperar mas de 6 h seguidas


def _parse_hhmm(value):
    if not value:
        return None
    try:
        parts = str(value).strip().split(":")
        hh, mm = int(parts[0]), int(parts[1])
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return hh * 60 + mm
    except (ValueError, IndexError):
        return None
    return None


def in_window(at, window_start, window_end):
    """True si `at` esta dentro de la ventana horaria permitida."""
    start, end = _parse_hhmm(window_start), _parse_hhmm(window_end)
    if start is None and end is None:
        return True
    now_m = at.hour * 60 + at.minute
    if start is not None and end is not None:
        if start <= end:
            return start <= now_m < end
        return now_m >= start or now_m < end      # vuelta de medianoche
    if start is not None:
        return now_m >= start
    return now_m < end


def seconds_to_window(at, window_start, window_end):
    """Segundos hasta que vuelva a abrir la ventana (0 si ya esta dentro)."""
    if in_window(at, window_start, window_end):
        return 0.0
    start = _parse_hhmm(window_start)
    if start is None:
        return _MAX_WAIT
    now_m = at.hour * 60 + at.minute
    mins = (start - now_m) % (24 * 60)
    return float(min(mins * 60, int(_MAX_WAIT)))


class Budget:
    """Ventana deslizante de 60 s + pausa minima + ventana horaria."""

    def __init__(self, conn_per_min=None, min_gap_s=None, window_start=None, window_end=None):
        merged = dict(DEFAULTS)
        merged.update({
            "conn_per_min": conn_per_min, "min_gap_s": min_gap_s,
            "window_start": window_start, "window_end": window_end,
        })
        try:
            self.conn_per_min = max(1, int(merged["conn_per_min"]))
        except (TypeError, ValueError):
            self.conn_per_min = DEFAULTS["conn_per_min"]
        try:
            self.min_gap_s = max(0.0, float(merged["min_gap_s"]))
        except (TypeError, ValueError):
            self.min_gap_s = DEFAULTS["min_gap_s"]
        self.window_start = merged["window_start"] or ""
        self.window_end = merged["window_end"] or ""
        self._hits = deque()      # epoch de cada accion ejecutada
        self._last = None

    def summary(self):
        return {"conn_per_min": self.conn_per_min, "min_gap_s": self.min_gap_s,
                "window_start": self.window_start, "window_end": self.window_end,
                "used_last_min": len(self._hits)}

    def wait_seconds(self, now=None):
        """0.0 si se puede lanzar ya; si no, segundos a esperar (acotado)."""
        now = time.time() if now is None else float(now)
        self._prune(now)
        waits = []

        outside = not in_window(datetime.fromtimestamp(now), self.window_start, self.window_end)
        if outside:
            waits.append(seconds_to_window(datetime.fromtimestamp(now),
                                           self.window_start, self.window_end))
        if len(self._hits) >= self.conn_per_min:
            waits.append(max(0.0, 60.0 - (now - self._hits[0])))
        if self._last is not None and self.min_gap_s > 0:
            waits.append(max(0.0, (self._last + self.min_gap_s) - now))

        return round(min(max(waits, default=0.0), _MAX_WAIT), 2)

    def consume(self, now=None):
        """Registra una accion lanzada (para llevar la cadencia real)."""
        now = time.time() if now is None else float(now)
        self._prune(now)
        self._hits.append(now)
        self._last = now

    def _prune(self, now):
        while self._hits and now - self._hits[0] >= 60.0:
            self._hits.popleft()


def budget_from_roe(roe):
    """Budget a partir del RoE del plan (con defectos seguros)."""
    roe = roe or {}
    st = roe.get("stealth") or {}
    return Budget(conn_per_min=st.get("conn_per_min"), min_gap_s=st.get("min_gap_s"),
                  window_start=st.get("window_start"), window_end=st.get("window_end"))
