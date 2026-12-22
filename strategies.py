
# STRATEGIYALAR FAYLI
#
# Har bir strategiya shu ko'rinishdagi funksiya:
#   @strategy("nomi")
#   def funksiya(df, price, atr):
#       return {"side": "BUY" yoki "SELL", "sl": ..., "tp": ..., "info": "izoh"}
#       signal yo'q bo'lsa: return None
#
# df    - yopilgan shamlar jadvali
# price - hozirgi narx
# atr   - o'rtacha harakat kattaligi (ATR, 14 sham)

import pandas as pd

import config

REGISTRY = {}


def strategy(name):
    def deco(fn):
        REGISTRY[name] = fn
        return fn
    return deco


def ema(series, period):
    return series.ewm(span=period, adjust=False).mean()


def calc_atr(df, period=14):
    h, l, c = df["high"], df["low"], df["close"]
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    return float(tr.rolling(period).mean().iloc[-1])


def fmt(x):
    if x < 10:
        return f"{x:.5f}"
    if x < 1000:
        return f"{x:.3f}"
    return f"{x:.2f}"


def _swings(values, swing, find_high):
    pts = []
    for i in range(swing, len(values) - swing):
        w = values[i - swing: i + swing + 1]
        if find_high and values[i] == max(w):
            pts.append(values[i])
        elif not find_high and values[i] == min(w):
            pts.append(values[i])
    return pts


def _cluster(points, tol):
    points = sorted(points)
    groups = []
    for p in points:
        if groups and abs(p - sum(groups[-1]) / len(groups[-1])) <= tol:
            groups[-1].append(p)
        else:
            groups.append([p])
    return [(sum(g) / len(g), len(g)) for g in groups]


@strategy("levels")
def levels(df, price, atr):
    p = config.LEVELS
    d = df.tail(p["lookback"])
    highs = d["high"].tolist()
    lows = d["low"].tolist()
    tol = atr * p["zone_atr"]

    res = [(l, n) for l, n in _cluster(_swings(highs, p["swing"], True), tol) if n >= p["min_touches"]]
    sup = [(l, n) for l, n in _cluster(_swings(lows, p["swing"], False), tol) if n >= p["min_touches"]]

    near = atr * p["near_atr"]
    cands = []
    for lvl, n in res:
        if lvl - near <= price <= lvl + near * 0.5:
            cands.append(("SELL", lvl, n, abs(price - lvl)))
    for lvl, n in sup:
        if lvl - near * 0.5 <= price <= lvl + near:
            cands.append(("BUY", lvl, n, abs(price - lvl)))
    if not cands:
        return None

    side, lvl, n, _ = min(cands, key=lambda c: c[3])
    if side == "SELL":
        sl = lvl + atr * p["sl_atr"]
        tp = price - (sl - price) * p["rr"]
        name = "Qarshilik (yuqori sath)"
    else:
        sl = lvl - atr * p["sl_atr"]
        tp = price + (price - sl) * p["rr"]
        name = "Qo'llab-quvvatlash (pastki sath)"
    return {"side": side, "sl": sl, "tp": tp, "level": lvl,
            "info": f"{name}: {fmt(lvl)} ({n} marta tegilgan)"}


@strategy("ema_cross")
def ema_cross(df, price, atr):
    p = config.EMA_CROSS
    if len(df) < p["slow"] + 5:
        return None
    f = ema(df["close"], p["fast"])
    s = ema(df["close"], p["slow"])
    up = f.iloc[-2] <= s.iloc[-2] and f.iloc[-1] > s.iloc[-1]
    down = f.iloc[-2] >= s.iloc[-2] and f.iloc[-1] < s.iloc[-1]
    if up:
        sl = price - atr * p["sl_atr"]
        return {"side": "BUY", "sl": sl, "tp": price + (price - sl) * p["rr"],
                "info": f"EMA{p['fast']} EMA{p['slow']} ni pastdan yuqoriga kesdi"}
    if down:
        sl = price + atr * p["sl_atr"]
        return {"side": "SELL", "sl": sl, "tp": price - (sl - price) * p["rr"],
                "info": f"EMA{p['fast']} EMA{p['slow']} ni yuqoridan pastga kesdi"}
    return None


# ------------------ 3-strategiya: impuls zona ------------------
# Kuchli impuls sham (oldingisini yutadi yoki 2x+ katta) paydo bo'ladi.
# Narx uzoqlashib, keyin impuls boshlangan joyga (impulsdan oldingi
# kichik sham tanasiga) qaytib kelganda, impuls tomoniga kiriladi.
# Stop-loss: impuls yoki undan oldingi shamdan qaysining soyasi uzun bo'lsa,
# o'sha soyaning narigi tomoniga. Take-profit: 1:3.
# Narx zonaga yaqinlashayotganda (hali yetib kelmasdan) kutilayotgan LIMIT signal beriladi.

@strategy("impulse_zone")
def impulse_zone(df, price, atr):
    p = config.IMPULSE
    d = df.tail(p["lookback"])
    o = d["open"].tolist()
    h = d["high"].tolist()
    l = d["low"].tolist()
    c = d["close"].tolist()
    n = len(d)

    for i in range(n - 1 - p["min_bars_after"], 0, -1):
        body = abs(c[i] - o[i])
        if body < atr * p["min_body_atr"]:
            continue
        prev_body = abs(c[i - 1] - o[i - 1])
        engulf = max(o[i], c[i]) >= h[i - 1] and min(o[i], c[i]) <= l[i - 1]
        big = body >= p["size_mult"] * prev_body
        if not (engulf or big):
            continue

        up = c[i] > o[i]
        b_top = max(o[i - 1], c[i - 1])
        b_bot = min(o[i - 1], c[i - 1])
        if p["entry"] == "near":
            entry = b_top if up else b_bot
        else:
            entry = b_bot if up else b_top

        if up:
            wick_imp = min(o[i], c[i]) - l[i]
            wick_base = b_bot - l[i - 1]
            ref = l[i] if wick_imp > wick_base else l[i - 1]
            sl = ref - atr * p["sl_buffer_atr"]
        else:
            wick_imp = h[i] - max(o[i], c[i])
            wick_base = h[i - 1] - b_top
            ref = h[i] if wick_imp > wick_base else h[i - 1]
            sl = ref + atr * p["sl_buffer_atr"]

        after_h = h[i + 1:]
        after_l = l[i + 1:]
        after_c = c[i + 1:]
        depart = p["depart_atr"] * atr

        if up:
            if max(after_h) - entry < depart:
                continue
            if min(after_c) <= sl:
                continue
            k = next(j for j, v in enumerate(after_h) if v - entry >= depart)
            touched = any(v <= entry for v in after_l[k + 1:])
            near = atr * p["near_atr"]
            if not (b_bot - 0.2 * atr <= price <= entry + near):
                continue
            if price <= sl:
                continue
        else:
            if entry - min(after_l) < depart:
                continue
            if max(after_c) >= sl:
                continue
            k = next(j for j, v in enumerate(after_l) if entry - v >= depart)
            touched = any(v >= entry for v in after_h[k + 1:])
            near = atr * p["near_atr"]
            if not (entry - near <= price <= b_top + 0.2 * atr):
                continue
            if price >= sl:
                continue

        if p["first_touch_only"] and touched:
            continue

        # narx zonaga hali yetib kelmagan bo'lsa: kutilayotgan (LIMIT) buyruq, kirish zona narxida.
        # narx zonaga allaqachon kirgan bo'lsa: hozirgi narxda kirish (MARKET).
        if up:
            order = "LIMIT" if price > entry else "MARKET"
        else:
            order = "LIMIT" if price < entry else "MARKET"
        fill = entry if order == "LIMIT" else price

        if (up and fill <= sl) or ((not up) and fill >= sl):
            continue
        risk = abs(fill - sl)
        if risk < atr * p["min_risk_atr"] or risk > atr * p["max_risk_atr"]:
            continue

        ratio = body / prev_body if prev_body > 0 else 99.0
        kind = "oldingi shamni yutdi" if engulf else f"oldingi shamdan {ratio:.1f}x katta"
        if up:
            side = "BUY"
            tp = fill + risk * p["rr"]
            direction = "o'sish"
        else:
            side = "SELL"
            tp = fill - risk * p["rr"]
            direction = "tushish"
        info = f"Impuls zona ({direction} impulsi, {kind}): {fmt(entry)}"
        if order == "LIMIT":
            info += f". Narx zonaga {abs(price - entry) / atr:.1f} ATR qoldi"
        return {"side": side, "sl": sl, "tp": tp, "level": entry,
                "entry": fill, "order": order, "info": info}
    return None
