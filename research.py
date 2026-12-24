# RESEARCH: bir nechta tayyor strategiya turini 1h va 4h da, spred hisobga olib, ikki qismga bo'lib sinaydi.
#   TRAIN = dastlabki 60% vaqt, TEST = oxirgi 40% (ko'rilmagan qism).
# Faqat TEST da ham sof foyda ko'rsatgan strategiya "TASDIQLANDI" bo'ladi.
# GitHub Actions'da qo'lda ishga tushiriladi (research.yml). Natija Telegram'ga yuboriladi.

import os
import time

import numpy as np
import pandas as pd

import backtest as bt
import config

TRAIN_FRAC = 0.60
MAX_HOLD = 100
COOLDOWN = 5
RRS = [1.0, 2.0, 3.0]
TFS = ["1h", "4h"]
WARM = 210


def spread_for(sym):
    s = sym.upper()
    if "XAU" in s:
        return 0.30
    if "JPY" in s:
        return 0.012
    if "GBP" in s:
        return 0.00015
    return 0.00012


def synth_df(ticker, tf):
    sizes = {"1h": 12000, "4h": 3000}
    n = sizes[tf]
    rng = np.random.default_rng(abs(hash((ticker, tf))) % (2 ** 32))
    base = 100.0 if ("JPY" in ticker) else (1.1 if "=X" in ticker else 2000.0)
    vol = base * (0.002 if tf == "1h" else 0.004)
    ret = rng.normal(0, vol, n)
    close = base + np.cumsum(ret)
    open_ = np.r_[close[0], close[:-1]]
    hi = np.maximum(open_, close) + np.abs(rng.normal(0, vol * 0.5, n))
    lo = np.minimum(open_, close) - np.abs(rng.normal(0, vol * 0.5, n))
    minutes = bt.BT[tf]["minutes"]
    idx = pd.date_range("2024-08-01", periods=n, freq=f"{minutes}min", tz="UTC")
    return pd.DataFrame({"open": open_, "high": hi, "low": lo, "close": close, "volume": 1.0}, index=idx)


def indicators(df):
    o, h, l, c = df["open"], df["high"], df["low"], df["close"]
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    I = {
        "o": o.values, "h": h.values, "l": l.values, "c": c.values,
        "atr": tr.rolling(14).mean().values,
        "e20": c.ewm(span=20, adjust=False).mean().values,
        "e50": c.ewm(span=50, adjust=False).mean().values,
        "e200": c.ewm(span=200, adjust=False).mean().values,
        "dhi": h.shift(1).rolling(20).max().values,
        "dlo": l.shift(1).rolling(20).min().values,
    }
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=0.5, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=0.5, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    I["rsi2"] = (100 - 100 / (1 + rs)).fillna(50).values
    hour = df.index.hour
    day = df.index.normalize()
    mask = pd.Series(hour < 7, index=df.index)
    I["hour"] = np.asarray(hour)
    I["ahi"] = h.where(mask).groupby(day).transform("max").values
    I["alo"] = l.where(mask).groupby(day).transform("min").values
    I["acnt"] = mask.astype(int).groupby(day).transform("sum").values
    I["day"] = np.asarray(day.view("int64") if hasattr(day, "view") else day.astype("int64"))
    return I


def trend_ok(I, t, dirn):
    if dirn == 1:
        return I["e50"][t] > I["e200"][t] and I["c"][t] > I["e200"][t]
    return I["e50"][t] < I["e200"][t] and I["c"][t] < I["e200"][t]


def gen_pullback(I):
    out = []
    o, h, l, c, atr = I["o"], I["h"], I["l"], I["c"], I["atr"]
    for t in range(WARM, len(c) - 1):
        a = atr[t]
        if a != a or a <= 0:
            continue
        for dirn in (1, -1):
            if not trend_ok(I, t, dirn):
                continue
            if dirn == 1:
                lo3 = min(l[t - 2:t + 1])
                if lo3 <= I["e20"][t] and c[t] > o[t] and c[t] > h[t - 1]:
                    sl = lo3 - 0.1 * a
                    out.append((t, 1, sl))
            else:
                hi3 = max(h[t - 2:t + 1])
                if hi3 >= I["e20"][t] and c[t] < o[t] and c[t] < l[t - 1]:
                    sl = hi3 + 0.1 * a
                    out.append((t, -1, sl))
    return [(t, d, sl) for t, d, sl in out if 0.5 * atr[t] <= abs(c[t] - sl) <= 3.0 * atr[t]]


def gen_breakout(I):
    out = []
    c, atr = I["c"], I["atr"]
    for t in range(WARM, len(c) - 1):
        a = atr[t]
        if a != a or a <= 0:
            continue
        if trend_ok(I, t, 1) and c[t] > I["dhi"][t] and c[t - 1] <= I["dhi"][t - 1]:
            out.append((t, 1, c[t] - 1.5 * a))
        if trend_ok(I, t, -1) and c[t] < I["dlo"][t] and c[t - 1] >= I["dlo"][t - 1]:
            out.append((t, -1, c[t] + 1.5 * a))
    return out


def gen_rsi2(I):
    out = []
    c, atr = I["c"], I["atr"]
    for t in range(WARM, len(c) - 1):
        a = atr[t]
        if a != a or a <= 0:
            continue
        if trend_ok(I, t, 1) and I["rsi2"][t] < 10:
            out.append((t, 1, c[t] - 2.0 * a))
        if trend_ok(I, t, -1) and I["rsi2"][t] > 90:
            out.append((t, -1, c[t] + 2.0 * a))
    return out


def gen_london(I):
    out = []
    c, atr = I["c"], I["atr"]
    done = set()
    for t in range(WARM, len(c) - 1):
        a = atr[t]
        if a != a or a <= 0:
            continue
        if not (7 <= I["hour"][t] <= 10) or I["acnt"][t] < 5:
            continue
        ahi, alo = I["ahi"][t], I["alo"][t]
        if ahi != ahi or alo != alo:
            continue
        if (ahi - alo) < 0.3 * a or (ahi - alo) > 3.0 * a:
            continue
        key_up, key_dn = (I["day"][t], 1), (I["day"][t], -1)
        if c[t] > ahi and c[t - 1] <= ahi and key_up not in done:
            done.add(key_up)
            if c[t] - alo <= 3.5 * a:
                out.append((t, 1, alo))
        if c[t] < alo and c[t - 1] >= alo and key_dn not in done:
            done.add(key_dn)
            if ahi - c[t] <= 3.5 * a:
                out.append((t, -1, ahi))
    return out


STRATS = {
    "pullback (trend + EMA20 ga qaytish)": (gen_pullback, TFS),
    "breakout (20 sham yutib chiqish + trend)": (gen_breakout, TFS),
    "rsi2 (trend ichida qisqa qaytish)": (gen_rsi2, TFS),
    "london (Osiyo diapazonidan chiqish)": (gen_london, ["1h"]),
}


def resolve(I, t, side, entry, sl, rr):
    h, l, c = I["h"], I["l"], I["c"]
    risk = abs(entry - sl)
    if risk <= 0:
        return None
    tp = entry + side * risk * rr
    last = min(t + MAX_HOLD, len(c) - 1)
    for j in range(t + 1, last + 1):
        if side == 1:
            hs, ht = l[j] <= sl, h[j] >= tp
        else:
            hs, ht = h[j] >= sl, l[j] <= tp
        if hs:
            return -1.0, risk
        if ht:
            return rr, risk
    return side * (c[last] - entry) / risk, risk


def run_cell(df, sym, tf, gen, rr):
    I = indicators(df)
    sigs = gen(I)
    sigs.sort()
    n = len(I["c"])
    split = WARM + int(TRAIN_FRAC * (n - WARM))
    sp = spread_for(sym)
    last = {}
    rows = {"train": [], "test": []}
    for t, side, sl in sigs:
        if t - last.get(side, -10 ** 9) < COOLDOWN:
            continue
        last[side] = t
        entry = I["c"][t]
        res = resolve(I, t, side, entry, sl, rr)
        if res is None:
            continue
        r, risk = res
        part = "train" if t < split else "test"
        rows[part].append((sym, tf, df.index[t], r, r - sp / risk))
    return rows, (df.index[0].date(), df.index[split].date(), df.index[-1].date())


def stats_from(rows, col):
    if not rows:
        return None
    rows = sorted(rows, key=lambda x: x[2])
    rs = [x[col] for x in rows]
    wins = [r for r in rs if r > 0]
    gl = abs(sum(r for r in rs if r <= 0))
    pf = sum(wins) / gl if gl > 0 else float("inf")
    cum = peak = dd = 0.0
    for r in rs:
        cum += r
        peak = max(peak, cum)
        dd = min(dd, cum - peak)
    return {"n": len(rs), "win": 100.0 * len(wins) / len(rs), "total": sum(rs),
            "avg": sum(rs) / len(rs), "pf": pf, "dd": dd}


def fs(s):
    if not s:
        return "bitim yo'q"
    pf = "∞" if s["pf"] == float("inf") else f"{s['pf']:.2f}"
    return f"{s['n']} bitim, yutuq {s['win']:.0f}%, o'rtacha {s['avg']:+.2f}R, PF {pf}, jami {s['total']:+.0f}R, pasayish {s['dd']:.0f}R"


def main():
    t0 = time.time()
    if os.environ.get("SYNTH") == "1":
        bt.fetch_long = lambda ticker, tf: synth_df(ticker, tf)
    data = []
    ranges = {}
    for sym, ticker in config.SYMBOLS.items():
        for tf in TFS:
            try:
                df = bt.fetch_long(ticker, tf)
                if df is None or len(df) < WARM + 100:
                    print(f"{sym} {tf}: ma'lumot yetarli emas", flush=True)
                    continue
                data.append((sym, tf, df))
                print(f"{sym} {tf}: {len(df)} sham", flush=True)
            except Exception as e:
                print(f"{sym} {tf} xatosi: {e}", flush=True)
    if not data:
        bt.send_telegram("RESEARCH: ma'lumot yuklanmadi.")
        return

    results = {}
    for name, (gen, tfs) in STRATS.items():
        for rr in RRS:
            agg = {"train": [], "test": []}
            for sym, tf, df in data:
                if tf not in tfs:
                    continue
                rows, rg = run_cell(df, sym, tf, gen, rr)
                ranges.setdefault(tf, rg)
                agg["train"] += rows["train"]
                agg["test"] += rows["test"]
            results[(name, rr)] = agg
        print(f"{name}: tayyor ({time.time() - t0:.0f}s)", flush=True)

    out = ["RESEARCH NATIJASI: tayyor strategiya turlari (1h va 4h, spred ayirilgan)"]
    out.append("Davr: " + "; ".join(f"{tf}: {a}..{b}..{c}" for tf, (a, b, c) in ranges.items()))
    out.append("TRAIN = dastlabki 60%, TEST = oxirgi 40% (ko'rilmagan). Natijalar sof (spred ayirilgan).")
    out.append("Kirish: sham yopilganda; SL/TP ATR yoki tuzilma bo'yicha; RR = foyda/xavf nisbati.")
    out.append("")

    ok_list = []
    ranked = sorted(results.items(), key=lambda kv: -(stats_from(kv[1]["train"], 4) or {"avg": -9})["avg"])
    for (name, rr), agg in ranked:
        tr = stats_from(agg["train"], 4)
        te = stats_from(agg["test"], 4)
        tg = stats_from(agg["test"], 3)
        out.append(f"{name}, RR 1:{rr:g}")
        out.append(f"  TRAIN: {fs(tr)}")
        out.append(f"  TEST:  {fs(te)}")
        if tg:
            out.append(f"  TEST spredsiz o'rtacha: {tg['avg']:+.2f}R")
        if tr and te and tr["avg"] > 0 and te["n"] >= 80 and te["avg"] >= 0.05 and te["pf"] >= 1.10:
            ok_list.append((name, rr, te))
    out.append("")
    out.append("HUKM (12 ta variant sinaldi, TRAIN va TEST ikkalasida foyda, kamida 80 bitim, o'rtacha >= +0.05R, PF >= 1.10):")
    if ok_list:
        for name, rr, te in ok_list:
            out.append(f"  TASDIQLANDI: {name}, RR 1:{rr:g}: TEST {te['avg']:+.2f}R, PF {te['pf']:.2f}, {te['n']} bitim")
        out.append("  Bu ham bir davr xolos. Botga qo'shishdan oldin demo hisobda kuzatish kerak.")
    else:
        out.append("  Hech biri tasdiqlanmadi: bu strategiyalar spredni yengib foyda bermadi.")
    out.append("")

    if ranked:
        (bname, brr), bagg = ranked[0]
        out.append(f"TRAIN bo'yicha eng yaxshi: {bname}, RR 1:{brr:g}. TEST juftlik/vaqt bo'yicha:")
        cells = {}
        for row in bagg["test"]:
            cells.setdefault((row[0], row[1]), []).append(row)
        for (sym, tf), rows in sorted(cells.items()):
            out.append(f"  {sym} {tf}: {fs(stats_from(rows, 4))}")
        out.append("")
    out.append("Eslatma: bu spred taxminiy (EURUSD 1.2, GBPUSD 1.5, USDJPY 1.2 pip, oltin 0.30$). Bir shamda SL va TP ikkalasi tegsa, SL hisoblanadi. O'tgan natija kelajakni kafolatlamaydi.")
    out.append(f"Vaqt: {time.time() - t0:.0f} s.")
    text = "\n".join(out)
    print(text)
    bt.send_telegram(text)


if __name__ == "__main__":
    main()
