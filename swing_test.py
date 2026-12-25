# SWING_TEST: "ekstremum qaytish" strategiyasini (swing_strategy.py) ikki qismga bo'lib sinaydi.
#   TRAIN (dastlabki 60%): eng yaxshi sozlamani tanlaymiz.
#   TEST (oxirgi 40%): tanlangan sozlama ko'rilmagan ma'lumotda ham ishlaydimi, tekshiramiz.
# Natija Telegram'ga yuboriladi. GitHub Actions'da qo'lda ishga tushiriladi (swing_test.yml).
# optimize.py va backtest.py repoda bo'lishi kerak.

import os
import random
import time
from multiprocessing import Pool

import backtest as bt
import config
import optimize as op
import swing_strategy as sw
from strategies import REGISTRY

STRAT = "swing_return"
N_COMBOS = int(os.environ.get("N_COMBOS", "60") or "60")
MIN_TRAIN_TRADES = int(os.environ.get("MIN_TRAIN_TRADES", "120"))
SEED = 11

GRID = {
    "swing_n": [3, 5, 8],
    "depart_atr": [1.0, 1.5, 2.0],
    "near_atr": [0.3, 0.6, 1.0],
    "small_body_atr": [0.4, 0.7],
    "entry": ["near", "far"],
    "sl_buffer_atr": [0.1, 0.25],
    "first_touch_only": [True, False],
    "rr": [2.0, 3.0],
    "trend": [True, False],      # trend filtri yoqilganmi
}


def run_combo(params):
    p = dict(params)
    use_filter = p.pop("trend")
    sw.SWING.update(p)
    fn = REGISTRY[STRAT]
    res = {"train": [], "test": []}
    for d in op.DATA:
        tr_s, te_s = [], []
        for t in sorted(d["wins"].keys()):
            price = float(d["closes"][t])
            sig = fn(d["wins"][t], price, d["atrs"][t])
            if sig:
                item = (t, sig, d["trends"][t], price)
                (tr_s if t < d["split"] else te_s).append(item)
        for part, sg in (("train", tr_s), ("test", te_s)):
            for ts, r, rn in op.simulate_part(d, sg, use_filter):
                res[part].append((d["sym"], d["tf"], ts, r, rn))
    return params, res


def params_short(p):
    return ", ".join(f"{k}={p[k]}" for k in GRID)


def sample_combos(base):
    rng = random.Random(SEED)
    keys = list(GRID.keys())
    seen = {tuple(base[k] for k in keys)}
    combos = [dict((k, base[k]) for k in keys)]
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
    base = {k: sw.SWING[k] for k in GRID if k != "trend"}
    base["trend"] = True
    op.prepare()
    if not op.DATA:
        bt.send_telegram("SWING_TEST: ma'lumot yuklanmadi.")
        return
    combos = sample_combos(base)
    print(f"{len(combos)} ta sozlama sinaladi, {os.cpu_count()} yadro", flush=True)

    results = []
    with Pool(processes=max(1, os.cpu_count() or 1)) as pool:
        for k, (params, res) in enumerate(pool.imap_unordered(run_combo, combos), 1):
            results.append((params, res))
            if k % 5 == 0:
                print(f"  {k}/{len(combos)} tayyor ({time.time() - t0:.0f}s)", flush=True)

    def key_of(p):
        return tuple(p[k] for k in GRID)
    base_res = next(r for p, r in results if key_of(p) == key_of(base))

    scored = []
    for p, r in results:
        s = op.stats_from(r["train"], 4)
        if s and s["n"] >= MIN_TRAIN_TRADES:
            scored.append((s["avg"], p, r, s))
    scored.sort(key=lambda x: -x[0])

    out = ["SWING_TEST NATIJASI: ekstremum qaytish strategiyasi (ikki qismga bo'lib sinov)"]
    ranges = {}
    for d in op.DATA:
        ranges.setdefault(d["tf"], (d["df"].index[0].date(), d["df"].index[d["split"]].date(), d["df"].index[-1].date()))
    out.append("TRAIN = tanlash qismi (dastlabki 60%), TEST = ko'rilmagan qism (oxirgi 40%).")
    out.append("Davr: " + "; ".join(f"{tf}: {a}..{b}..{c}" for tf, (a, b, c) in ranges.items()))
    out.append("Natijalar SOF: taxminiy spred (EURUSD 1.2, GBPUSD 1.5, USDJPY 1.2 pip, oltin 0.30$) ayirilgan.")
    out.append(f"Sinalgan sozlamalar: {len(combos)}. Tanlash mezoni: TRAIN dagi sof o'rtacha R (kamida {MIN_TRAIN_TRADES} bitim).")
    out.append("")
    out.append("BOSHLANG'ICH SOZLAMA")
    out.append(f"  TRAIN: {op.fmt_stats(op.stats_from(base_res['train'], 4))}")
    out.append(f"  TEST:  {op.fmt_stats(op.stats_from(base_res['test'], 4))}")
    out.append(f"  TEST (spredsiz): {op.fmt_stats(op.stats_from(base_res['test'], 3))}")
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
        out.append(f"   TRAIN: {op.fmt_stats(s)}")
        out.append(f"   TEST:  {op.fmt_stats(op.stats_from(r['test'], 4))}")
    out.append("")

    best_avg, bp, br, bs = scored[0]
    ts = op.stats_from(br["test"], 4)
    ts_gross = op.stats_from(br["test"], 3)
    out.append("YAKUNIY SINOV: 1-o'rindagi sozlama")
    ok = bool(ts and ts["n"] >= 60 and ts["avg"] >= 0.05 and ts["pf"] >= 1.10 and ts["avg"] >= 0.5 * bs["avg"])
    if ok:
        verdict = "TASDIQLANDI: TEST da ham sof foyda ko'rsatdi. Botga qo'shish mumkin (avval demo hisobda kuzating)."
    elif ts and ts["avg"] > 0:
        verdict = "SUST: TEST da foyda juda kichik yoki bitim kam. Hozircha botga qo'shmang."
    else:
        verdict = "TASDIQLANMADI: TEST da sof foyda yo'q. Bu strategiya (bu sozlamalarda) spredni yenga olmadi."
    out.append(f"  TEST (sof): {op.fmt_stats(ts)}")
    out.append(f"  TEST (spredsiz): {op.fmt_stats(ts_gross)}")
    out.append("  " + verdict)
    out.append("")

    out.append("TEST bo'yicha juftlik/vaqt (1-o'rindagi sozlama, sof):")
    cells = {}
    for row in br["test"]:
        cells.setdefault((row[0], row[1]), []).append(row)
    for (sym, tf), rows in sorted(cells.items()):
        out.append(f"  {sym} {tf}: {op.fmt_stats(op.stats_from(rows, 4))}")
    out.append("")

    if ok:
        out.append("Tasdiqlangan sozlama (botga qo'shish uchun menga yuboring):")
        out.append("  " + params_short(bp))
        out.append("")
    out.append("Eslatma: 60 ga yaqin sozlama sinalgani uchun TRAIN natijasi doim chiroyli ko'rinadi. Faqat TEST ga ishoning. "
               "TEST ham bir davr xolos, demo hisobda kuzatish shart. 15m uchun ma'lumot atigi ~2 oylik. O'tgan natija kelajakni kafolatlamaydi.")
    out.append(f"Vaqt: {time.time() - t0:.0f} s.")
    text = "\n".join(out)
    print(text)
    bt.send_telegram(text)


if __name__ == "__main__":
    main()
