# SATH QAYTISH strategiyasi ("level_bounce")
# G'oya: narx bir joyga kamida 3 marta tegib qaytgan bo'lsa, bu kuchli sath (qarshilik yoki qo'llab-quvvatlash).
# Narx shu sathga yana yaqinlashganda:
#   yuqori sathda (qarshilik)  -> SELL
#   pastki sathda (qo'llab-quvvatlash) -> BUY
# Tasdiq (confirm=True): oxirgi yopilgan sham sathga tegib (yoki uzun soya qoldirib) orqaga qaytgan bo'lsin.
# Sath buzilgan bo'lsa (narx uning narigi tomonida yopilgan bo'lsa), u hisobga olinmaydi.
# Stop-loss sathdan (yoki tegish soyasidan) narida. Take-profit: RR.

from strategies import strategy, fmt

LB = {
    "lookback": 120,       # nechta oxirgi shamdan sath qidiriladi
    "min_touches": 3,      # sath kamida necha marta tegilgan bo'lsin
    "swing": 3,            # cho'qqi aniqlash uchun chap/o'ng shamlar soni
    "zone_atr": 0.5,       # bir sath zonasining kengligi (ATR)
    "near_atr": 0.4,       # narx sathga shuncha ATR yaqin bo'lganda signal
    "confirm": True,       # oxirgi sham sathdan qaytganini tasdiqlashi kerakmi
    "sl_atr": 1.0,         # stop sathdan (soyadan) shuncha ATR narida
    "rr": 2.0,             # take-profit = stop masofasi x rr
    "min_risk_atr": 0.5,   # stop juda yaqin bo'lsa signal bermaydi
    "max_risk_atr": 3.0,   # stop juda uzoq bo'lsa signal bermaydi
}


def _pivots(vals, s, find_high):
    pts = []
    for i in range(s, len(vals) - s):
        w = vals[i - s: i + s + 1]
        if (find_high and vals[i] == max(w)) or ((not find_high) and vals[i] == min(w)):
            pts.append((i, vals[i]))
    return pts


def _clusters(pts, tol):
    pts = sorted(pts, key=lambda x: x[1])
    groups = []
    for i, v in pts:
        if groups and abs(v - sum(x[1] for x in groups[-1]) / len(groups[-1])) <= tol:
            groups[-1].append((i, v))
        else:
            groups.append([(i, v)])
    return [(sum(x[1] for x in g) / len(g), len(g), max(x[0] for x in g)) for g in groups]


@strategy("level_bounce")
def level_bounce(df, price, atr):
    p = LB
    d = df.tail(p["lookback"])
    o = d["open"].tolist()
    h = d["high"].tolist()
    l = d["low"].tolist()
    c = d["close"].tolist()
    n = len(d)
    if n < 20:
        return None
    s = p["swing"]
    tol = atr * p["zone_atr"]
    near = atr * p["near_atr"]

    res = [x for x in _clusters(_pivots(h, s, True), tol) if x[1] >= p["min_touches"]]
    sup = [x for x in _clusters(_pivots(l, s, False), tol) if x[1] >= p["min_touches"]]

    cands = []
    for lvl, k, last in res:
        if max(c[last:]) > lvl + tol:          # sath yuqoriga buzilgan
            continue
        if lvl - near <= price <= lvl + near * 0.5:
            cands.append(("SELL", lvl, k, abs(price - lvl)))
    for lvl, k, last in sup:
        if min(c[last:]) < lvl - tol:          # sath pastga buzilgan
            continue
        if lvl - near * 0.5 <= price <= lvl + near:
            cands.append(("BUY", lvl, k, abs(price - lvl)))
    cands.sort(key=lambda x: x[3])

    ro, rh, rl, rc = o[-1], h[-1], l[-1], c[-1]
    rng = max(rh - rl, 1e-12)
    for side, lvl, k, _ in cands:
        if side == "SELL":
            ref = max(lvl, rh) if p["confirm"] else lvl
            if p["confirm"]:
                touched = rh >= lvl - near * 0.5 and rc < lvl
                reject = rc < ro or (rh - max(ro, rc)) / rng >= 0.4
                if not (touched and reject):
                    continue
            sl = ref + atr * p["sl_atr"]
            risk = sl - price
        else:
            ref = min(lvl, rl) if p["confirm"] else lvl
            if p["confirm"]:
                touched = rl <= lvl + near * 0.5 and rc > lvl
                reject = rc > ro or (min(ro, rc) - rl) / rng >= 0.4
                if not (touched and reject):
                    continue
            sl = ref - atr * p["sl_atr"]
            risk = price - sl
        if risk < atr * p["min_risk_atr"] or risk > atr * p["max_risk_atr"]:
            continue
        if side == "SELL":
            tp = price - risk * p["rr"]
            name = "Qarshilik (yuqori sath)"
        else:
            tp = price + risk * p["rr"]
            name = "Qo'llab-quvvatlash (pastki sath)"
        return {"side": side, "sl": sl, "tp": tp, "level": lvl,
                "info": f"{name}: {fmt(lvl)} ({k} marta tegilgan, tasdiq: {'ha' if p['confirm'] else 'yoq'})"}
    return None
