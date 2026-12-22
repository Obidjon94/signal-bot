# OPTIMIZE: impulse_zone sozlamalarini ikki qismga bo'lib sinaydi.
#   1-qism (TRAIN, dastlabki 60% vaqt): eng yaxshi sozlamani tanlaymiz.
#   2-qism (TEST, oxirgi 40% vaqt): tanlangan sozlama ko'rilmagan ma'lumotda ham ishlaydimi, tekshiramiz.
# Natija Telegram'ga yuboriladi. GitHub Actions'da qo'lda ishga tushiriladi (optimize.yml).

import os
import random
import sys
import time
from datetime import timedelta
from multiprocessing import Pool

import numpy as np
import pandas as pd

import backtest as bt
import config
from strategies import REGISTRY, calc_atr

STRAT = "impulse_zone"
TRAIN_FRAC = 0.60
N_COMBOS = int(os.environ.get("N_COMBOS", "60") or "60")
MIN_TRAIN_TRADES = int(os.environ.get("MIN_TRAIN_TRADES", "120"))
SEED = 7

GRID = {
    "size_mult": [1.5, 2.0, 2.5, 3.0],
    "min_body_atr": [0.8, 1.0, 1.3, 1.6],
    "depart_atr": [0.7, 1.0, 1.5, 2.0],
    "near_atr": [0.3, 0.6, 1.0, 1.5],
    "sl_buffer_atr": [0.05, 0.1, 0.25],
    "min_bars_after": [2, 3, 5],
}

# taxminiy spred (narx birligida). Haqiqiy brokeringizda boshqacha bo'lishi mumkin.
def spread_for(sym):
    s = sym.upper()
    if "XAU" in s:
        return 0.30
    if "JPY" in s:
        return 0.012
    if "GBP" in s:
        return 0.00015
    return 0.00012

DATA = []   # [{sym, tf, df, wins, atrs, trends, split}]


def synth_df(ticker, tf):
    """Faqat sinov uchun: tasodifiy ma'lumot (SYNTH=1)."""
    sizes = {"15m": 4000, "1h": 12000, "4h": 3000, "1d": 2500}
    n = sizes[tf]
    rng = np.random.default_rng(abs(hash((ticker, tf))) % (2 ** 32))
    base = 1.1 if "=X" in ticker else 2000.0
    vol = base * (0.0008 if tf == "15m" else 0.002 if tf == "1h" else 0.004)
    ret = rng.normal(0, vol, n)
    close = base + np.cumsum(ret)
    open_ = np.r_[close[0], close[:-1]]
    hi = np.maximum(open_, close) + np.abs(rng.normal(0, vol * 0.5, n))
    lo = np.minimum(open_, close) - np.abs(rng.normal(0, vol * 0.5, n))
    minutes = bt.BT[tf]["minutes"]
    idx = pd.date_range("2024-08-01", periods=n, freq=f"{minutes}min", tz="UTC")
    return pd.DataFrame({"open": open_, "high": hi, "low": lo, "close": close, "volume": 1.0}, index=idx)


def prepare():
    if os.environ.get("SYNTH") == "1":
        bt.fetch_long = lambda ticker, tf: synth_df(ticker, tf)
    for sym, ticker in config.SYMBOLS.items():
        for tf in config.TIMEFRAMES:
            if tf not in bt.BT:
                continue
            try:
                df = bt.fetch_long(ticker, tf)
                if df is None or len(df) < bt.START + 50:
                    print(f"{sym} {tf}: ma'lumot yetarli emas")
                    continue
                htf = config.HIGHER_TF.get(tf, tf) if config.TREND_USE_HIGHER_TF else tf
                hdf = df if htf == tf else bt.fetch_long(ticker, htf)
                trend_fn = bt.make_trend_fn(hdf, bt.BT[htf]["minutes"]) if (hdf is not None and config.TREND_FILTER) else None
                n = len(df)
                ends = df.index + timedelta(minutes=bt.BT[tf]["minutes"])
                closes = df["close"].values
                wins, atrs, trends = {}, {}, {}
                for t in range(bt.START, n - 1):
                    w = df.iloc[max(0, t - 130): t]
                    a = calc_atr(w)
                    if not a or a != a:
                        continue
                    wins[t] = w
                    atrs[t] = a
                    trends[t] = trend_fn(ends[t]) if trend_fn else None
                split = bt.START + int(TRAIN_FRAC * (n - bt.START))
                DATA.append({"sym": sym, "tf": tf, "df": df, "closes": closes, "wins": wins,
                             "atrs": atrs, "trends": trends, "split": split})
                print(f"{sym} {tf}: {n} sham tayyor", flush=True)
            except Exception as e:
                print(f"{sym} {tf} xatosi: {e}", flush=True)


def simulate_part(d, sigs, use_filter=True):
    """sigs: [(t, sig, trend, price)] -> [(vaqt, R_yalpi, R_sof)]"""
    df = d["df"]
    last_bar = {}
    out = []
    sp = spread_for(d["sym"])
    for t, sig, trend, price in sigs:
        side = sig["side"]
        if use_filter and config.TREND_FILTER:
            if trend is None:
                continue
            if trend == "SIDE" and not config.ALLOW_SIDEWAYS:
                continue
            if (trend == "UP" and side == "SELL") or (trend == "DOWN" and side == "BUY"):
                continue
        if t - last_bar.get(side, -10 ** 9) < config.COOLDOWN_BARS:
            continue
        last_bar[side] = t
        entry = sig.get("entry", price)
        if sig.get("order") == "LIMIT":
            r = bt.resolve_limit(df, t, sig, entry)
        else:
            r = bt.resolve(df, t, sig, entry)
        if r is None:
            continue
        risk = abs(entry - sig["sl"])
        if risk <= 0:
            continue
        out.append((df.index[t], r, r - sp / risk))
    return out


def run_combo(params):
    """Bitta sozlamani barcha juftlik/vaqtlarda sinaydi. Qaytaradi: {'train': [...], 'test': [...]} (sym, tf, vaqt, r, r_sof)."""
    config.IMPULSE.update(params)
    fn = REGISTRY[STRAT]
    res = {"train": [], "test": []}
    for d in DATA:
        tr_s, te_s = [], []
        for t in sorted(d["wins"].keys()):
            price = float(d["closes"][t])
            sig = fn(d["wins"][t], price, d["atrs"][t])
            if sig:
                item = (t, sig, d["trends"][t], price)
                (tr_s if t < d["split"] else te_s).append(item)
        for part, sg in (("train", tr_s), ("test", te_s)):
            for ts, r, rn in simulate_part(d, sg):
                res[part].append((d["sym"], d["tf"], ts, r, rn))
    return params, res


def stats_from(rows, col):
    """rows: (sym, tf, ts, r, rn); col: 3 yalpi, 4 sof"""
    if not rows:
        return None
    rows = sorted(rows, key=lambda x: x[2])
    rs = [x[col] for x in rows]
    wins = [r for r in rs if r > 0]
    loss = [r for r in rs if r <= 0]
    gl = abs(sum(loss))
    pf = sum(wins) / gl if gl > 0 else float("inf")
    cum = peak = dd = 0.0
    for r in rs:
        cum += r
        peak = max(peak, cum)
        dd = min(dd, cum - peak)
    return {"n": len(rs), "win": 100.0 * len(wins) / len(rs), "total": sum(rs),
            "avg": sum(rs) / len(rs), "pf": pf, "dd": dd}


def fmt_stats(s):
    if not s:
        return "bitim yo'q"
    pf = "∞" if s["pf"] == float("inf") else f"{s['pf']:.2f}"
    return (f"{s['n']} bitim, yutuq {s['win']:.0f}%, jami {s['total']:+.1f}R, "
            f"o'rtacha {s['avg']:+.2f}R, PF {pf}, pasayish {s['dd']:.0f}R")


def params_short(p):
    return (f"size_mult={p['size_mult']}, min_body_atr={p['min_body_atr']}, depart_atr={p['depart_atr']}, "
            f"near_atr={p['near_atr']}, sl_buffer_atr={p['sl_buffer_atr']}, min_bars_after={p['min_bars_after']}")


def sample_combos(base):
    rng = random.Random(SEED)
    keys = list(GRID.keys())
    seen = {tuple(base[k] for k in keys)}
    combos = [dict((k, base[k]) for k in keys)]        # 1-chi: hozirgi sozlama
    guard = 0
    while len(combos) < N_COMBOS + 1 and guard < 100000:
        guard += 1
        c = {k: rng.choice(GRID[k]) for k in keys}
        key = tuple(c[k] for k in keys)
        if key in seen:
            continue
        seen.add(key)
        combos.append(c)
    return combos


def main():
    t0 = time.time()
    base = {k: config.IMPULSE[k] for k in GRID}
    base_full = dict(config.IMPULSE)
    prepare()
    if not DATA:
        print("Ma'lumot yo'q")
        bt.send_telegram("OPTIMIZE: ma'lumot yuklanmadi.")
        return
    combos = sample_combos(base)
    print(f"{len(combos)} ta sozlama sinaladi, {os.cpu_count()} yadro", flush=True)

    results = []
    with Pool(processes=max(1, os.cpu_count() or 1)) as pool:
        for k, (params, res) in enumerate(pool.imap_unordered(run_combo, combos), 1):
            results.append((params, res))
            if k % 5 == 0:
                print(f"  {k}/{len(combos)} tayyor ({time.time() - t0:.0f}s)", flush=True)

    # baseline va nomzodlar
    def key_of(p):
        return tuple(p[k] for k in GRID)
    base_key = key_of(base)
    base_res = next(r for p, r in results if key_of(p) == base_key)

    scored = []
    for p, r in results:
        s = stats_from(r["train"], 4)
        if s and s["n"] >= MIN_TRAIN_TRADES:
            scored.append((s["avg"], p, r, s))
    scored.sort(key=lambda x: -x[0])

    out = ["OPTIMIZE NATIJASI: impulse_zone (ikki qismga bo'lib sinov)"]
    ranges = {}
    for d in DATA:
        ranges.setdefault(d["tf"], (d["df"].index[0].date(), d["df"].index[d["split"]].date(), d["df"].index[-1].date()))
    out.append("TRAIN = tanlash qismi (dastlabki 60%), TEST = ko'rilmagan qism (oxirgi 40%).")
    out.append("Davr: " + "; ".join(f"{tf}: {a}..{b}..{c}" for tf, (a, b, c) in ranges.items()))
    out.append("Natijalar SOF: taxminiy spred (EURUSD 1.2, GBPUSD 1.5, USDJPY 1.2 pip, oltin 0.30$) ayirilgan.")
    out.append(f"Sinalgan sozlamalar: {len(combos)}. Tanlash mezoni: TRAIN dagi sof o'rtacha R (kamida {MIN_TRAIN_TRADES} bitim).")
    out.append("")

    out.append("HOZIRGI SOZLAMA")
    out.append(f"  TRAIN: {fmt_stats(stats_from(base_res['train'], 4))}")
    out.append(f"  TEST:  {fmt_stats(stats_from(base_res['test'], 4))}")
    out.append(f"  TEST (spredsiz): {fmt_stats(stats_from(base_res['test'], 3))}")
    out.append("")

    if not scored:
        out.append(f"Hech bir sozlama TRAIN da kamida {MIN_TRAIN_TRADES} bitim bermadi.")
        text = "\n".join(out)
        print(text)
        bt.send_telegram(text)
        return

    out.append("TRAIN BO'YICHA ENG YAXSHI 3 SOZLAMA (TEST ularni birinchi marta ko'radi)")
    for rank, (avg, p, r, s) in enumerate(scored[:3], 1):
        out.append(f"{rank}) {params_short(p)}")
        out.append(f"   TRAIN: {fmt_stats(s)}")
        out.append(f"   TEST:  {fmt_stats(stats_from(r['test'], 4))}")
    out.append("")

    best_avg, bp, br, bs = scored[0]
    ts = stats_from(br["test"], 4)
    ts_gross = stats_from(br["test"], 3)
    out.append("YAKUNIY SINOV: 1-o'rindagi sozlama")
    # qaror
    ok = bool(ts and ts["n"] >= 60 and ts["avg"] >= 0.05 and ts["pf"] >= 1.10 and ts["avg"] >= 0.5 * bs["avg"])
    if ok:
        verdict = "TASDIQLANDI: TEST da ham sof foyda ko'rsatdi. Sozlamani qoldirish mumkin (demo hisobda kuzatib boring)."
    elif ts and ts["avg"] > 0:
        verdict = "SUST: TEST da foyda juda kichik yoki bitim kam. Hozircha almashtirmang."
    else:
        verdict = "TASDIQLANMADI: TEST da sof foyda yo'q. Bu sozlama tasodifiy edi, almashtirmang."
    out.append(f"  TEST (sof): {fmt_stats(ts)}")
    out.append(f"  TEST (spredsiz): {fmt_stats(ts_gross)}")
    out.append("  " + verdict)
    out.append("")

    out.append("TEST bo'yicha juftlik/vaqt (1-o'rindagi sozlama, sof):")
    cells = {}
    for sym, tf, tsx, r, rn in br["test"]:
        cells.setdefault((sym, tf), []).append((sym, tf, tsx, r, rn))
    for (sym, tf), rows in sorted(cells.items()):
        out.append(f"  {sym} {tf}: {fmt_stats(stats_from(rows, 4))}")
    out.append("")

    if ok:
        out.append("config.py dagi IMPULSE ichida shularni almashtiring:")
        for k in GRID:
            out.append(f'    "{k}": {bp[k]},')
        out.append("")
    out.append("Eslatma: 60 ga yaqin sozlama sinalgani uchun TRAIN natijasi doim chiroyli ko'rinadi. Faqat TEST ga ishoning. "
               "TEST ham bir davr xolos, demo hisobda kuzatish shart. O'tgan natija kelajakni kafolatlamaydi.")
    out.append(f"Vaqt: {time.time() - t0:.0f} s.")
    text = "\n".join(out)
    print(text)
    bt.send_telegram(text)


if __name__ == "__main__":
    main()
