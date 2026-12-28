
# BACKTEST: strategiyalarni tarixiy ma'lumotda sinab, natijani Telegram'ga yuboradi.
# GitHub Actions'da qo'lda ishga tushiriladi (backtest.yml).

import os
import sys
from datetime import timedelta

import numpy as np
import pandas as pd
import requests
import yfinance as yf

import config
import level_bounce  # noqa: F401
import reversal  # noqa: F401
import swing_strategy  # noqa: F401
from strategies import REGISTRY, calc_atr, ema

TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHAT_ID = os.environ.get("CHAT_ID", "")

# Yahoo cheklovlari: 15m faqat ~60 kun, 60m ~2 yil, 1d ko'p yil
BT = {
    "15m": {"interval": "15m", "period": "59d", "resample": None, "minutes": 15},
    "1h":  {"interval": "60m", "period": "729d", "resample": None, "minutes": 60},
    "4h":  {"interval": "60m", "period": "729d", "resample": "4h", "minutes": 240},
    "1d":  {"interval": "1d", "period": "10y", "resample": None, "minutes": 1440},
}

START = 100          # birinchi shu shamlar tahlilsiz o'tkazib yuboriladi
MAX_HOLD = 150       # bitim shuncha shamda yopilmasa, joriy narxda yopiladi
LIMIT_EXPIRE = 12    # kutilayotgan buyruq shuncha shamda to'lmasa, bekor bo'ladi
RISK_PCT = 1.0       # har bitimda balansning necha foizi xavf ostida (taxminiy hisob uchun)

_cache = {}


def fetch_long(ticker, tf):
    key = (ticker, tf)
    if key in _cache:
        return _cache[key]
    spec = BT[tf]
    df = yf.Ticker(ticker).history(period=spec["period"], interval=spec["interval"], auto_adjust=False)
    if df is None or df.empty:
        _cache[key] = None
        return None
    df.columns = [c.lower() for c in df.columns]
    df = df[["open", "high", "low", "close", "volume"]].dropna()
    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC")
    else:
        df.index = df.index.tz_convert("UTC")
    if spec["resample"]:
        df = df.resample(spec["resample"]).agg(
            {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
        ).dropna()
    _cache[key] = df
    return df


def trend_array(htf_df):
    close = htf_df["close"]
    f = ema(close, config.EMA_FAST).values
    s = ema(close, config.EMA_SLOW).values
    c = close.values
    out = [None] * len(c)
    for k in range(len(c)):
        if k + 1 < config.EMA_SLOW + 5:
            continue
        if f[k] > s[k] and c[k] > s[k]:
            out[k] = "UP"
        elif f[k] < s[k] and c[k] < s[k]:
            out[k] = "DOWN"
        else:
            out[k] = "SIDE"
    return out


def make_trend_fn(htf_df, htf_minutes):
    ends = (htf_df.index + timedelta(minutes=htf_minutes)).values
    arr = trend_array(htf_df)

    def trend_at(ts):
        k = int(np.searchsorted(ends, pd.Timestamp(ts).to_datetime64(), side="right")) - 1
        if k < 0:
            return None
        return arr[k]
    return trend_at


def collect_signals(df, trend_fn, strategies, base_minutes):
    sigs = []
    n = len(df)
    closes = df["close"].values
    ends = df.index + timedelta(minutes=base_minutes)
    for t in range(START, n - 1):
        closed = df.iloc[max(0, t - 400): t]
        price = float(closes[t])
        atr = calc_atr(closed)
        if not atr or atr != atr:
            continue
        trend = trend_fn(ends[t]) if trend_fn else None
        for strat in strategies:
            sig = REGISTRY[strat](closed, price, atr)
            if sig:
                sigs.append((t, strat, sig, trend, price))
    return sigs


def resolve(df, t, sig, entry):
    sl, tp = sig["sl"], sig["tp"]
    buy = sig["side"] == "BUY"
    risk = abs(entry - sl)
    if risk <= 0:
        return None
    rr = abs(tp - entry) / risk
    hi = df["high"].values
    lo = df["low"].values
    cl = df["close"].values
    last = min(t + MAX_HOLD, len(df) - 1)
    for j in range(t + 1, last + 1):
        if buy:
            hit_sl, hit_tp = lo[j] <= sl, hi[j] >= tp
        else:
            hit_sl, hit_tp = hi[j] >= sl, lo[j] <= tp
        if hit_sl:          # bir shamda ikkalasi tegsa, ehtiyotkor hisob: avval SL
            return -1.0
        if hit_tp:
            return rr
    move = (cl[last] - entry) if buy else (entry - cl[last])
    return move / risk


def resolve_limit(df, t, sig, entry):
    sl, tp = sig["sl"], sig["tp"]
    buy = sig["side"] == "BUY"
    if abs(entry - sl) <= 0:
        return None
    hi = df["high"].values
    lo = df["low"].values
    fill = None
    for j in range(t + 1, min(t + LIMIT_EXPIRE, len(df) - 1) + 1):
        if buy:
            if lo[j] <= entry:
                fill = j
                break
            if hi[j] >= tp:          # to'lmasdan TP ga yetib ketdi: bitim bo'lmaydi
                return None
        else:
            if hi[j] >= entry:
                fill = j
                break
            if lo[j] <= tp:
                return None
    if fill is None:
        return None
    # to'ldirilgan shamda faqat SL tekshiriladi (ehtiyotkor hisob)
    if buy and lo[fill] <= sl:
        return -1.0
    if (not buy) and hi[fill] >= sl:
        return -1.0
    return resolve(df, fill, sig, entry)


def simulate(df, sigs, use_filter):
    last_bar = {}
    trades = []
    for t, strat, sig, trend, price in sigs:
        side = sig["side"]
        if use_filter and config.TREND_FILTER and not sig.get("counter_trend"):
            if trend is None:
                continue
            if trend == "SIDE" and not config.ALLOW_SIDEWAYS:
                continue
            if (trend == "UP" and side == "SELL") or (trend == "DOWN" and side == "BUY"):
                continue
        key = (strat, side)
        if t - last_bar.get(key, -10 ** 9) < config.COOLDOWN_BARS:
            continue
        last_bar[key] = t
        entry = sig.get("entry", price)
        if sig.get("order") == "LIMIT":
            r = resolve_limit(df, t, sig, entry)
        else:
            r = resolve(df, t, sig, entry)
        if r is None:
            continue
        trades.append((df.index[t], r))
    return trades


def stats(trades):
    if not trades:
        return None
    trades = sorted(trades, key=lambda x: x[0])
    rs = [r for _, r in trades]
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r <= 0]
    total = sum(rs)
    gross_loss = abs(sum(losses))
    pf = (sum(wins) / gross_loss) if gross_loss > 0 else float("inf")
    peak = 0.0
    cum = 0.0
    dd = 0.0
    for r in rs:
        cum += r
        peak = max(peak, cum)
        dd = min(dd, cum - peak)
    return {"n": len(rs), "win": 100.0 * len(wins) / len(rs), "total": total,
            "avg": total / len(rs), "pf": pf, "dd": dd}


def line(name, s):
    if not s:
        return f"{name}: bitim yo'q"
    pf = "∞" if s["pf"] == float("inf") else f"{s['pf']:.2f}"
    return (f"{name}: {s['n']} bitim, yutuq {s['win']:.0f}%, jami {s['total']:+.1f}R, "
            f"o'rtacha {s['avg']:+.2f}R, PF {pf}, max pasayish {s['dd']:.1f}R")


def send_telegram(text):
    if not TOKEN or not CHAT_ID:
        return
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    for i in range(0, len(text), 3800):
        try:
            requests.post(url, data={"chat_id": CHAT_ID, "text": text[i:i + 3800]}, timeout=20)
        except Exception as e:
            print("Telegram xatosi:", e)


def main():
    strategies = config.STRATEGIES
    by_filter = {True: {}, False: {}}      # {use_filter: {strat: [trades]}}
    detail = {}                            # {(strat, sym, tf): [trades]} (filtr bilan)
    ranges = {}

    for sym, ticker in config.SYMBOLS.items():
        for tf in config.TIMEFRAMES:
            if tf not in BT:
                continue
            try:
                df = fetch_long(ticker, tf)
                if df is None or len(df) < START + 50:
                    print(f"{sym} {tf}: ma'lumot yetarli emas")
                    continue
                htf = config.HIGHER_TF.get(tf, tf) if config.TREND_USE_HIGHER_TF else tf
                hdf = df if htf == tf else fetch_long(ticker, htf)
                trend_fn = make_trend_fn(hdf, BT[htf]["minutes"]) if (hdf is not None and config.TREND_FILTER) else None
                sigs = collect_signals(df, trend_fn, strategies, BT[tf]["minutes"])
                ranges[tf] = (df.index[0].date(), df.index[-1].date())
                for use_filter in (True, False):
                    for strat in strategies:
                        one = [x for x in sigs if x[1] == strat]
                        tr = simulate(df, one, use_filter)
                        by_filter[use_filter].setdefault(strat, []).extend(tr)
                        if use_filter:
                            detail[(strat, sym, tf)] = tr
                print(f"{sym} {tf}: tayyor, signallar: {len(sigs)}")
            except Exception as e:
                print(f"{sym} {tf} xatosi: {e}")

    out = ["BACKTEST NATIJASI (tarixiy ma'lumot)"]
    if ranges:
        out.append("Davr: " + ", ".join(f"{tf}: {a}..{b}" for tf, (a, b) in ranges.items()))
    out.append("R = bitimdagi xavf birligi. -1R = stop-loss, +3R = take-profit (1:3).")
    out.append("")
    out.append("TREND FILTRI BILAN (hozirgi sozlama)" if config.TREND_FILTER else "TREND FILTRI O'CHIQ")
    for strat in strategies:
        s = stats(by_filter[True].get(strat, []))
        out.append(line(strat, s))
        if s:
            out.append(f"  ~ har bitimda balansning {RISK_PCT:g}% xavf qilinsa: {s['total'] * RISK_PCT:+.1f}% (davr uchun)")
    out.append("")
    out.append("JUFTLIK VA VAQT BO'YICHA (filtr bilan):")
    for (strat, sym, tf), tr in sorted(detail.items()):
        s = stats(tr)
        if s:
            out.append(line(f"{strat} {sym} {tf}", s))
    if config.TREND_FILTER:
        out.append("")
        out.append("TREND FILTRISIZ (barcha signallar):")
        for strat in strategies:
            out.append(line(strat, stats(by_filter[False].get(strat, []))))
    out.append("")
    out.append("Eslatma: spred, komissiya va slippage hisobga olinmagan. Bir shamda SL va TP ikkalasi tegsa, SL hisoblanadi. O'tgan natija kelajak foydasini kafolatlamaydi.")
    text = "\n".join(out)
    print(text)
    send_telegram(text)


if __name__ == "__main__":
    main()
