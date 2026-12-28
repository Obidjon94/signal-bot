# BURILISH strategiyasi ("reversal")
# G'oya (BUY): narx kuchli tushadi -> minimum -> yuqoriga sakraydi -> qaytadi, lekin minimumni
# yangilamaydi (balandroq past) -> kuchli yashil sham oldingi sham maksimumidan yuqorida yopiladi.
# Shu sham yopilganda BUY. SELL shuning teskarisi. Stop ikkinchi pastdan narida.
# OLDINDAN signal: sakrashdan keyin narx minimumga qaytayotganda (hali yetmasdan) LIMIT beriladi.

from strategies import strategy, fmt

REV = {
    "lookback": 30,       # oxirgi nechta shamda burilish qidiriladi
    "drop_bars": 20,      # minimumgacha tushish shuncha sham ichida o'lchanadi
    "drop_atr": 3.0,      # oldingi tushish kamida shuncha ATR
    "bounce_atr": 1.5,    # minimumdan sakrash kamida shuncha ATR
    "pullback_atr": 0.5,  # sakrashdan keyin qaytish kamida shuncha ATR
    "recent": 4,          # ikkinchi past oxirgi shuncha sham ichida bo'lsin
    "body_atr": 0.6,      # tasdiq shami tanasi kamida shuncha ATR
    "sl_buffer_atr": 0.2,
    "max_risk_atr": 4.0,
    "rr": 2.0,
    "zone_atr": 0.5,      # oldindan signal: kirish narxi minimumdan shuncha ATR tepada
    "near_atr": 0.8,      # narx kirish narxiga shuncha ATR qolganda signal
}


def _bottom(o, h, l, c, price, atr, p):
    """BUY shartlari. Topilsa (sl, ikkinchi past), aks holda None."""
    n = len(c)
    # tasdiq shami: yashil, kuchli, oldingi sham maksimumidan yuqorida yopilgan
    if c[-1] - o[-1] < p["body_atr"] * atr or c[-1] <= h[-2]:
        return None
    start = max(0, n - p["lookback"])
    i = min(range(start, n), key=lambda k: l[k])          # asosiy minimum
    if i > n - 4:
        return None
    before = h[max(0, i - p["drop_bars"]):i + 1]
    if max(before) - l[i] < p["drop_atr"] * atr:
        return None
    first = max(i + 1, n - p["recent"])
    j = min(range(first, n), key=lambda k: l[k])          # ikkinchi (balandroq) past
    if j <= i + 1 or l[j] <= l[i]:
        return None
    peak = max(h[i + 1:j])
    if peak - l[i] < p["bounce_atr"] * atr or peak - l[j] < p["pullback_atr"] * atr:
        return None
    # signal faqat birinchi tasdiq shamida
    for k in range(j, n - 1):
        if c[k] - o[k] >= p["body_atr"] * atr and c[k] > h[k - 1]:
            return None
    sl = l[j] - p["sl_buffer_atr"] * atr
    if not 0 < price - sl <= p["max_risk_atr"] * atr:
        return None
    return sl, l[j]


def _early(o, h, l, c, price, atr, p):
    """Oldindan BUY LIMIT. Topilsa (kirish, sl, minimum), aks holda None."""
    n = len(c)
    i = min(range(max(0, n - p["lookback"]), n), key=lambda k: l[k])
    if i > n - 3:
        return None
    if max(h[max(0, i - p["drop_bars"]):i + 1]) - l[i] < p["drop_atr"] * atr:
        return None
    q = max(range(i + 1, n), key=lambda k: h[k])          # sakrash cho'qqisi
    if h[q] - l[i] < p["bounce_atr"] * atr:
        return None
    entry = l[i] + p["zone_atr"] * atr
    if not entry < price <= entry + p["near_atr"] * atr:
        return None
    if any(v <= entry for v in l[q + 1:]):                # faqat birinchi qaytish
        return None
    return entry, l[i] - p["sl_buffer_atr"] * atr, l[i]


@strategy("reversal")
def reversal(df, price, atr):
    p = REV
    d = df.tail(p["lookback"] + p["drop_bars"])
    if len(d) < p["lookback"]:
        return None
    o, h, l, c = (d[x].tolist() for x in ("open", "high", "low", "close"))
    for side in ("BUY", "SELL"):
        k = 1 if side == "BUY" else -1
        if k == 1:
            res = _bottom(o, h, l, c, price, atr, p)
        else:  # SELL: narxlarni teskari ag'darib, xuddi shu qoida
            res = _bottom([-x for x in o], [-x for x in l], [-x for x in h],
                          [-x for x in c], -price, atr, p)
        if not res:
            if k == 1:
                early = _early(o, h, l, c, price, atr, p)
            else:
                early = _early([-x for x in o], [-x for x in l], [-x for x in h],
                               [-x for x in c], -price, atr, p)
            if not early:
                continue
            entry, sl, level = (k * x for x in early)
            return {"side": side, "sl": sl, "tp": entry + (entry - sl) * p["rr"], "level": level,
                    "entry": entry, "order": "LIMIT", "counter_trend": True,
                    "info": f"Burilish (oldindan): narx {fmt(level)} ga qaytmoqda"}
        sl, level = k * res[0], k * res[1]
        risk = abs(price - sl)
        name = "Pastdan" if k == 1 else "Tepadan"
        return {"side": side, "sl": sl, "tp": price + k * risk * p["rr"], "level": level,
                "counter_trend": True,
                "info": f"{name} burilish: {fmt(level)} dan qaytdi (trendga qarshi bo'lishi mumkin)"}
    return None
