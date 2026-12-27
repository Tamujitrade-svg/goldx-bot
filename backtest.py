"""
GoldX Bot — Test de la règle « cassure de la zone d'Asie » sur des prix passés.

Usage :
    python backtest.py prix.csv [--cost 1.0] [--slippage 0.0]

Le fichier CSV doit contenir des bougies de 15 min avec les colonnes :
    time, open, high, low, close      (time en UTC)

Les résultats sont donnés en « R » = nombre de fois la mise risquée.
Hypothèses prudentes : entrée à l'ouverture de la bougie suivante, et si le
stop et l'objectif sont touchés dans la même bougie, on compte le stop.
"""

from __future__ import annotations

import argparse
import itertools

import pandas as pd

from core.asia_breakout import EXIT_H, MIN_BARS_REQUIRED, add_indicators, find_setup


def run_backtest(df: pd.DataFrame, cost: float = 1.0, slippage: float = 0.0) -> pd.DataFrame:
    """Renvoie un DataFrame des trades : time, side, R, sl_distance."""
    df = add_indicators(df).iloc[MIN_BARS_REQUIRED:]
    trades = []
    for _, day in df.groupby("day"):
        setup = find_setup(day)
        if setup is None:
            continue
        after = day[day["time"] > setup.signal_time]
        if len(after) == 0:
            continue
        s = 1 if setup.side == "BUY" else -1
        entry = float(after["open"].iloc[0]) + s * slippage
        stop, target = setup.levels(entry)
        result = None
        for _, bar in after.iterrows():
            if s == 1:
                if bar["low"] <= stop:
                    result = stop - entry
                    break
                if bar["high"] >= target:
                    result = target - entry
                    break
            else:
                if bar["high"] >= stop:
                    result = entry - stop
                    break
                if bar["low"] <= target:
                    result = entry - target
                    break
            if bar["hh"] >= EXIT_H:
                result = s * (float(bar["close"]) - entry)
                break
        if result is None:
            result = s * (float(after["close"].iloc[-1]) - entry)
        trades.append((setup.signal_time, setup.side, (result - cost) / setup.sl_distance, setup.sl_distance))
    return pd.DataFrame(trades, columns=["time", "side", "R", "sl_distance"])


def summarize(trades: pd.DataFrame) -> str:
    if trades.empty:
        return "Aucun trade."
    cum = trades["R"].cumsum()
    monthly = trades.set_index("time")["R"].resample("MS").sum()
    worst_streak = max(
        (len(list(g)) for is_loss, g in itertools.groupby(trades["R"] < 0) if is_loss), default=0
    )
    lines = [
        f"Trades            : {len(trades)}",
        f"Gagnants          : {100 * (trades['R'] > 0).mean():.0f} %",
        f"Gain total        : {trades['R'].sum():+.1f} R",
        f"Gain moyen/trade  : {trades['R'].mean():+.3f} R",
        f"Achats / Ventes   : {trades[trades.side == 'BUY']['R'].sum():+.1f} R / {trades[trades.side == 'SELL']['R'].sum():+.1f} R",
        f"Pire passage vide : {(cum - cum.cummax()).min():.1f} R",
        f"Mois gagnants     : {(monthly > 0).sum()} sur {len(monthly)}",
        f"Pire mois         : {monthly.min():+.1f} R",
        f"Pertes de suite   : {worst_streak} au maximum",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Test de la règle zone d'Asie sur des prix passés")
    parser.add_argument("csv", help="Fichier CSV de bougies 15 min (time UTC, open, high, low, close)")
    parser.add_argument("--cost", type=float, default=1.0, help="Frais par trade en $ par once (défaut 1.0)")
    parser.add_argument("--slippage", type=float, default=0.0, help="Glissement à l'entrée en $ (défaut 0)")
    args = parser.parse_args()

    df = pd.read_csv(args.csv)
    df["time"] = pd.to_datetime(df["time"], utc=True)
    trades = run_backtest(df, cost=args.cost, slippage=args.slippage)
    print(summarize(trades))


if __name__ == "__main__":
    main()
