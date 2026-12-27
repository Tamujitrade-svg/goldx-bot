"""
GoldX Bot — Règle « cassure de la zone d'Asie » (XAU/USD, bougies de 15 min)

Règle testée sur 2 ans de prix réels (2025 et 2026), voir backtest.py :

  1. Zone d'Asie : plus haut et plus bas entre 00:00 et 07:00 UTC
     (21 h → 4 h en Guyane).
  2. Entre 07:00 et 16:00 UTC (4 h → 13 h en Guyane), on attend la première
     bougie de 15 min qui CLÔTURE au-dessus du plus haut (achat) ou sous le
     plus bas (vente).
  3. Le trade n'est pris que dans le sens de la tendance de fond
     (moyennes EMA 200 et EMA 800 en 15 min).
  4. Stop au milieu de la zone d'Asie (au minimum 0,5 ATR).
     Objectif = 3 fois le risque. Sortie forcée à 20:00 UTC (17 h Guyane).
  5. Un seul trade par jour.

Toutes les heures sont en UTC. Le DataFrame doit avoir une colonne `time`
en UTC et des bougies de 15 min CLÔTURÉES uniquement.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Optional

import numpy as np
import pandas as pd

# ── Paramètres de la règle (ceux du test — ne pas modifier sans re-tester) ────
ASIA_START_H = 0.0      # début de la zone d'Asie (UTC)
ASIA_END_H = 7.0        # fin de la zone d'Asie = début de la fenêtre d'entrée
ENTRY_END_H = 16.0      # fin de la fenêtre d'entrée (UTC)
EXIT_H = 20.0           # sortie forcée (UTC)
MIN_ASIA_BARS = 20      # nombre minimum de bougies pour une zone d'Asie valable
EMA_FAST = 200
EMA_SLOW = 800
ATR_PERIOD = 56
MIN_SL_ATR = 0.5        # stop minimum, en multiple d'ATR
TP_R = 3.0              # objectif, en multiple du risque
MIN_BARS_REQUIRED = 900 # historique minimum pour que les moyennes soient fiables

Side = Literal["BUY", "SELL"]


@dataclass
class Setup:
    """Un signal de la règle, calculé sur la bougie qui casse la zone."""
    side: Side
    signal_time: pd.Timestamp   # heure d'ouverture (UTC) de la bougie de cassure
    signal_close: float
    asia_high: float
    asia_low: float
    sl_distance: float          # distance du stop, en $ par once
    atr: float

    @property
    def tp_distance(self) -> float:
        return TP_R * self.sl_distance

    def levels(self, entry: float) -> tuple[float, float]:
        """Renvoie (stop, objectif) pour un prix d'entrée donné."""
        if self.side == "BUY":
            return entry - self.sl_distance, entry + self.tp_distance
        return entry + self.sl_distance, entry - self.tp_distance


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Ajoute tendance, ATR et heure décimale UTC. `df.time` doit être en UTC."""
    df = df.sort_values("time").reset_index(drop=True).copy()
    close = df["close"]
    df["ema_fast"] = close.ewm(span=EMA_FAST, adjust=False).mean()
    df["ema_slow"] = close.ewm(span=EMA_SLOW, adjust=False).mean()
    prev_close = close.shift()
    tr = pd.concat(
        [df["high"] - df["low"], (df["high"] - prev_close).abs(), (df["low"] - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    df["atr"] = tr.rolling(ATR_PERIOD).mean()
    up = (df["ema_fast"] > df["ema_slow"]) & (close > df["ema_fast"])
    down = (df["ema_fast"] < df["ema_slow"]) & (close < df["ema_fast"])
    df["trend"] = np.where(up, 1, np.where(down, -1, 0))
    df["day"] = df["time"].dt.normalize()
    df["hh"] = df["time"].dt.hour + df["time"].dt.minute / 60.0
    return df


def find_setup(day_bars: pd.DataFrame) -> Optional[Setup]:
    """
    Cherche le signal du jour dans les bougies d'UNE journée UTC
    (déjà passées par add_indicators). Renvoie None s'il n'y en a pas (encore).
    """
    asia = day_bars[(day_bars["hh"] >= ASIA_START_H) & (day_bars["hh"] < ASIA_END_H)]
    window = day_bars[(day_bars["hh"] >= ASIA_END_H) & (day_bars["hh"] < ENTRY_END_H)]
    if len(asia) < MIN_ASIA_BARS or len(window) == 0:
        return None

    hi, lo = float(asia["high"].max()), float(asia["low"].min())
    mid = (hi + lo) / 2.0

    for _, bar in window.iterrows():
        atr = float(bar["atr"])
        if not np.isfinite(atr) or atr <= 0:
            continue
        close = float(bar["close"])
        if close > hi and bar["trend"] == 1:
            return Setup("BUY", bar["time"], close, hi, lo, max(close - mid, MIN_SL_ATR * atr), atr)
        if close < lo and bar["trend"] == -1:
            return Setup("SELL", bar["time"], close, hi, lo, max(mid - close, MIN_SL_ATR * atr), atr)
    return None


def latest_signal(closed_bars: pd.DataFrame) -> tuple[Optional[Setup], str]:
    """
    Pour le robot en direct. `closed_bars` = bougies de 15 min clôturées (UTC).
    Renvoie (setup, état). Le setup n'est renvoyé que si la cassure vient
    de se produire sur la DERNIÈRE bougie clôturée (signal « frais »).
    """
    if closed_bars is None or len(closed_bars) < MIN_BARS_REQUIRED:
        return None, f"Historique insuffisant ({0 if closed_bars is None else len(closed_bars)} bougies, {MIN_BARS_REQUIRED} nécessaires)"

    df = add_indicators(closed_bars)
    today = df["day"].iloc[-1]
    day_bars = df[df["day"] == today]
    last_time = df["time"].iloc[-1]
    last_hh = float(df["hh"].iloc[-1])

    setup = find_setup(day_bars)
    if setup is None:
        if last_hh < ASIA_END_H:
            return None, "Zone d'Asie en construction"
        if last_hh >= ENTRY_END_H - 0.25:
            return None, "Fenêtre d'entrée terminée — pas de trade aujourd'hui"
        return None, "En attente d'une cassure dans le sens de la tendance"
    if setup.signal_time == last_time:
        return setup, "SIGNAL"
    return None, f"Signal du jour déjà passé ({setup.side} à {setup.signal_time:%H:%M} UTC)"


def lot_size(balance: float, risk_percent: float, sl_distance: float,
             contract_size: float = 100.0, min_lot: float = 0.01, max_lot: float = 5.0) -> float:
    """Taille de position pour risquer `risk_percent` % du compte (1 lot = 100 onces)."""
    if sl_distance <= 0:
        return min_lot
    lots = (balance * risk_percent / 100.0) / (sl_distance * contract_size)
    return round(max(min_lot, min(lots, max_lot)), 2)
