# BITIMLAR JURNALI: bot yuborgan har bir signalni yozib boradi, keyin TP yoki SL tegdimi, tekshiradi
# va haftada bir marta Telegram'ga xulosa yuboradi.
# Ma'lumotlar journal.json faylida saqlanadi (bot uni o'zi GitHub'ga yozadi).
# R = bitimdagi xavf birligi: -1R = stop-loss, +3R = take-profit (1:3 bo'lsa).

import json
from datetime import datetime, timezone, timedelta

import numpy as np

JOURNAL_FILE = "journal.json"
LIMIT_EXPIRE_BARS = 12     # kutilayotgan buyruq shuncha shamda to'lmasa, bekor bo'ladi
MAX_HOLD_BARS = 150        # bitim shuncha shamda yopilmasa, joriy narxda yopiladi
REPORT_EVERY_DAYS = 7
KEEP_CLOSED = 100000      # natijalar o'chib ketmasligi uchun
TZ_LOCAL = timezone(timedelta(hours=5))   # Toshkent vaqti


def spread_for(sym):
    s = sym.upper()
    if "XAU" in s:
        return 0.30
    if "JPY" in s:
        return 0.012
    if "GBP" in s:
        return 0.00015
    return 0.00012


def load():
    try:
        with open(JOURNAL_FILE, "r") as f:
            j = json.load(f)
    except Exception:
        j = {}
    j.setdefault("entries", [])
    j.setdefault("last_report", 0)
    return j


def save(j):
    open_e = [e for e in j["entries"] if e["status"] in ("open", "pending")]
    closed = [e for e in j["entries"] if e["status"] not in ("open", "pending")]
    closed = closed[-KEEP_CLOSED:]
    j["entries"] = sorted(closed + open_e, key=lambda e: e["ts"])
    with open(JOURNAL_FILE, "w") as f:
        json.dump(j, f, indent=1)


def log_signal(j, sym, ticker, tf, strat, sig, price, ts):
    order = sig.get("order", "MARKET")
    entry = float(sig.get("entry", price))
    j["entries"].append({
        "id": f"{sym}|{tf}|{strat}|{sig['side']}|{int(ts)}",
        "sym": sym, "ticker": ticker, "tf": tf, "strat": strat,
        "side": sig["side"], "order": order,
        "entry": entry, "sl": float(sig["sl"]), "tp": float(sig["tp"]),
        "ts": int(ts),
        "status": "pending" if order == "LIMIT" else "open",
        "r": None, "net": None, "end_ts": None,
    })


def _bars(df):
    idx = df.index
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    starts = np.array([t.timestamp() for t in idx])
    return (starts, df["high"].values.astype(float), df["low"].values.astype(float),
            df["close"].values.astype(float))


def evaluate(e, bars, minutes):
    """Bitta yozuvni tarixiy shamlar bo'yicha baholaydi. e ni yangilaydi."""
    starts, hi, lo, cl = bars
    n = len(starts)
    if n == 0:
        return
    if starts[0] > e["ts"] + minutes * 60:
        e["status"] = "nodata"
        return
    buy = e["side"] == "BUY"
    entry, sl, tp = e["entry"], e["sl"], e["tp"]
    risk = abs(entry - sl)
    if risk <= 0:
        e["status"] = "nodata"
        return
    rr = abs(tp - entry) / risk
    i0 = int(np.searchsorted(starts, e["ts"], side="left"))
    fill_i = None if e["order"] == "LIMIT" else i0 - 1
    status = e["status"]

    def finish(st, r, j):
        e["status"] = st
        e["r"] = round(r, 3) if r is not None else None
        if r is not None:
            e["net"] = round(r - spread_for(e["sym"]) / risk, 3)
        e["end_ts"] = int(starts[min(j, n - 1)])

    for j in range(i0, n):
        if e["order"] == "LIMIT" and fill_i is None:
            if j - i0 >= LIMIT_EXPIRE_BARS:
                finish("cancelled", None, j)
                return
            filled = (lo[j] <= entry) if buy else (hi[j] >= entry)
            tp_first = (hi[j] >= tp) if buy else (lo[j] <= tp)
            if filled:
                fill_i = j
                sl_hit = (lo[j] <= sl) if buy else (hi[j] >= sl)
                if sl_hit:
                    finish("loss", -1.0, j)
                    return
                continue
            if tp_first:
                finish("cancelled", None, j)
                return
            continue
        # bitim ochiq
        if j - fill_i >= MAX_HOLD_BARS:
            move = (cl[j - 1] - entry) if buy else (entry - cl[j - 1])
            finish("timeout", move / risk, j)
            return
        sl_hit = (lo[j] <= sl) if buy else (hi[j] >= sl)
        tp_hit = (hi[j] >= tp) if buy else (lo[j] <= tp)
        if sl_hit:
            finish("loss", -1.0, j)
            return
        if tp_hit:
            finish("win", rr, j)
            return
    e["status"] = "pending" if fill_i is None else "open"


def _stats(rows):
    n = len(rows)
    if n == 0:
        return None
    gross = [e["r"] for e in rows]
    net = [e["net"] for e in rows]
    wins = sum(1 for e in rows if e["r"] > 0)
    return {"n": n, "win": 100.0 * wins / n, "gross": sum(gross), "net": sum(net), "avg": sum(net) / n}


def _line(name, s):
    return (f"{name}: {s['n']} bitim, yutuq {s['win']:.0f}%, jami {s['gross']:+.1f}R "
            f"(spred bilan {s['net']:+.1f}R, o'rtacha {s['avg']:+.2f}R)")


def build_report(j, now_ts):
    es = j["entries"]
    if not es:
        return "BITIMLAR JURNALI\nHali signal yozilmagan. Signal kelganda bu yerda hisoblanadi."
    closed = [e for e in es if e["status"] in ("win", "loss", "timeout") and e["r"] is not None]
    n_open = sum(1 for e in es if e["status"] == "open")
    n_pend = sum(1 for e in es if e["status"] == "pending")
    n_canc = sum(1 for e in es if e["status"] == "cancelled")
    first = datetime.fromtimestamp(es[0]["ts"], TZ_LOCAL).strftime("%Y-%m-%d")
    out = ["BITIMLAR JURNALI (bot yuborgan signallar natijasi)"]
    out.append(f"Boshlangan: {first}. Yopilgan bitimlar: {len(closed)}, ochiq: {n_open}, kutilayotgan: {n_pend}, bekor bo'lgan: {n_canc}.")
    out.append("R = xavf birligi. -1R = stop-loss, +TP = foyda. 'Spred bilan' taxminiy spred ayirilgan natija.")
    out.append("")
    s = _stats(closed)
    if not s:
        out.append("Hali yopilgan bitim yo'q.")
    else:
        out.append(_line("JAMI", s))
        week_ago = now_ts - 7 * 86400
        wk = [e for e in closed if (e["end_ts"] or 0) >= week_ago]
        sw = _stats(wk)
        out.append(_line("So'nggi 7 kun", sw) if sw else "So'nggi 7 kun: yopilgan bitim yo'q")
        out.append("")
        out.append("Strategiya bo'yicha:")
        for strat in sorted({e["strat"] for e in closed}):
            out.append("  " + _line(strat, _stats([e for e in closed if e["strat"] == strat])))
        out.append("")
        out.append("Juftlik va vaqt bo'yicha:")
        keys = sorted({(e["sym"], e["tf"]) for e in closed})
        for sym, tf in keys:
            out.append("  " + _line(f"{sym} {tf}", _stats([e for e in closed if e["sym"] == sym and e["tf"] == tf])))
        out.append("")
        out.append("Oxirgi 5 yopilgan bitim:")
        for e in sorted(closed, key=lambda x: x["end_ts"] or 0)[-5:]:
            d = datetime.fromtimestamp(e["end_ts"], TZ_LOCAL).strftime("%m-%d %H:%M")
            out.append(f"  {d} {e['sym']} {e['tf']} {e['side']} ({e['strat']}): {e['r']:+.1f}R")
    out.append("")
    if len(closed) < 30:
        out.append("Eslatma: 30 dan kam bitim bo'yicha xulosa chiqarish ertaroq. Kamida 50-100 bitim kuzating.")
    out.append("Narx Yahoo ma'lumoti bo'yicha hisoblanadi, brokeringiz narxidan farq qilishi mumkin. O'tgan natija kelajakni kafolatlamaydi.")
    return "\n".join(out)


def update_and_report(j, fetch_fn, tf_minutes, send_fn, now_ts, force=False):
    cache = {}
    for e in j["entries"]:
        if e["status"] not in ("open", "pending"):
            continue
        key = (e["ticker"], e["tf"])
        if key not in cache:
            try:
                df = fetch_fn(e["ticker"], e["tf"])
                cache[key] = _bars(df) if df is not None and len(df) else None
            except Exception as ex:
                print(f"Jurnal: {key} ma'lumot olinmadi: {ex}")
                cache[key] = None
        if cache[key] is not None:
            evaluate(e, cache[key], tf_minutes[e["tf"]])

    if j["entries"] and j["last_report"] == 0:
        j["last_report"] = j["entries"][0]["ts"]
    due = bool(j["entries"]) and (now_ts - j["last_report"] >= REPORT_EVERY_DAYS * 86400)
    if force or due:
        if send_fn(build_report(j, now_ts)):
            j["last_report"] = int(now_ts)
