"""
STRATEGIYALAR FAYLI

Har bir strategiya shu ko'rinishdagi funksiya:

    @strategy("nomi")
    def funksiya(df, price, atr):
        ...
        return {"side": "BUY" yoki "SELL", "sl": stoploss, "tp": takeprofit, "info": "izoh"}
        # signal yo'q bo'lsa: return None

df    - yopilgan shamlar jadvali (ustunlar: open, hi"""
STRATEGIYALAR FAYLI

Har bir strategiya shu ko'rinishdagi funksiya:

    @strategy("nomi")
    def funksiya(df, price, atr):
        ...
        return {"side": "BUY" yoki "SELL", "sl": stoploss, "tp": takeprofit, "info": "izoh"}
        # signal yo'q bo'lsa: return None

df    - yopilgan shamlar jadvali (ustunlar: open, high, low, close, volume), oxirgisi eng yangisi
price - hozirgi narx
atr   - o'rtacha harakat kattaligi (ATR, 14 sham)

Yangi strategiya qo'shish uchun pastdagi SHABLON'dan nusxa oling,
keyin config.py dagi STRATEGIES ro'yxatiga nomini yozing.
"""

import pandas as pd

import config

REGISTRY = {}


def strategy(name):
    def deco(fn):
        REGISTRY[name] = fn
        return fn
    return deco


# ------------------ yordamchi funksiyalar ------------------

def ema(series, period):
    return series.ewm(span=period, adjust=False).mean()


def calc_atr(df, period=14):
    h, l, c = df["high"], df["low"], df["close"]
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    return float(tr.rolling(period).mean().iloc[-1])


def fmt(x):
    """Narxni chiroyli ko'rsatish (juftlikka qarab xona soni)."""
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


# ------------------ 1-strategiya: sathlar ------------------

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


# ------------------ 2-strategiya: EMA kesishishi (namuna) ------------------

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
    return Nonegh, low, close, volume), oxirgisi eng yangisi
price - hozirgi narx
atr   - o'rtacha harakat kattaligi (ATR, 14 sham)

Yangi strategiya qo'shish uchun pastdagi SHABLON'dan nusxa oling,
keyin config.py dagi STRATEGIES ro'yxatiga nomini yozing.
"""

import pandas as pd

import config

REGISTRY = {}


def strategy(name):
    def deco(fn):
        REGISTRY[name] = fn
        return fn
    return deco


# ------------------ yordamchi funksiyalar ------------------

def ema(series, period):
    return series.ewm(span=period, adjust=False).mean()


def calc_atr(df, period=14):
    h, l, c = df["high"], df["low"], df["close"]
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    return float(tr.rolling(period).mean().iloc[-1])


def fmt(x):
    """Narxni chiroyli ko'rsatish (juftlikka qarab xona soni)."""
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


# ------------------ 1-strategiya: sathlar ------------------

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


# ------------------ 2-strategiya: EMA kesishishi (namuna) ------------------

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
