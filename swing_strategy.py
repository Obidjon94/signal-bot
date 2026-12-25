# EKSTREMUM QAYTISH strategiyasi ("swing_return")
# G'oya: narx o'z maksimumini (yoki minimumini) topdi va orqaga ketdi. Yurib-yurib shu
# ekstremumga yana yaqinlashganda (tegib yoki uzun soya qoldirib qaytadi) teskari tomonga kiramiz:
#   maksimum yonida  -> SELL, kirish joyi: maksimum yonidagi kichik YASHIL sham
#   minimum yonida   -> BUY,  kirish joyi: minimum yonidagi kichik QIZIL sham
# Kichik sham topilmasa: ekstremumni hosil qilgan shamning tanasidan (open/close) kiramiz.
# Stop-loss ekstremumdan narida. Take-profit: RR (hozir 1:3).
# Narx zonaga hali yetib kelmagan bo'lsa, kutilayotgan LIMIT buyruq signali beriladi.

from strategies import strategy, fmt

SWING = {
    "lookback": 100,          # nechta oxirgi shamdan ekstremum qidiriladi
    "swing_n": 5,             # ekstremum: chap va o'ng tomonda shuncha sham undan past (yuqori) bo'lsin
    "depart_atr": 1.5,        # narx ekstremumdan kamida shuncha ATR uzoqlashgan bo'lsin
    "near_atr": 0.6,          # narx zonaga shuncha ATR yaqinlashganda signal
    "small_body_atr": 0.6,    # "kichik sham" tanasi eng ko'pi bilan shuncha ATR
    "cand_range": 2,          # kichik shamni ekstremumdan chap-o'ngga shuncha shamgacha qidiradi
    "entry": "near",          # "near": narx birinchi tegadigan tana chekkasi, "far": narigi chekka
    "sl_buffer_atr": 0.1,     # stop ekstremumdan qo'shimcha masofa (ATR)
    "first_touch_only": True, # faqat zonaga birinchi qaytishda signal
    "min_risk_atr": 0.3,      # stop juda yaqin bo'lsa signal bermaydi
    "max_risk_atr": 3.0,      # stop juda uzoq bo'lsa signal bermaydi
    "rr": 3.0,                # take-profit = stop masofasi x rr
}


def _check(top, i, o, h, l, c, n, price, atr, p):
    s = p["swing_n"]
    buf = atr * p["sl_buffer_atr"]
    ext = h[i] if top else l[i]

    # ekstremum (pivot) tekshiruvi
    if top:
        if h[i] < max(h[i - s:i + s + 1]):
            return None
    else:
        if l[i] > min(l[i - s:i + s + 1]):
            return None

    # kichik sham: ekstremum yonida, teskari rangda (maksimumda yashil, minimumda qizil)
    cand = []
    for j in range(max(0, i - p["cand_range"]), min(n - 1, i + p["cand_range"]) + 1):
        if abs(c[j] - o[j]) > p["small_body_atr"] * atr:
            continue
        if top and c[j] > o[j]:
            cand.append(j)
        if (not top) and c[j] < o[j]:
            cand.append(j)
    if cand:
        if top:
            j = max(cand, key=lambda x: (h[x], -abs(x - i)))
            kind = "kichik yashil sham"
        else:
            j = min(cand, key=lambda x: (l[x], abs(x - i)))
            kind = "kichik qizil sham"
    else:
        j = i
        kind = "ekstremum sham tanasi"
    b_top = max(o[j], c[j])
    b_bot = min(o[j], c[j])

    if top:
        entry = b_bot if p["entry"] == "near" else b_top
        sl = ext + buf
    else:
        entry = b_top if p["entry"] == "near" else b_bot
        sl = ext - buf

    after_h = h[i + 1:]
    after_l = l[i + 1:]
    after_c = c[i + 1:]
    if not after_h:
        return None
    depart = p["depart_atr"] * atr
    near = p["near_atr"] * atr

    if top:
        if ext - min(after_l) < depart:
            return None
        if max(after_c) > ext:
            return None
        k = next(x for x, v in enumerate(after_l) if ext - v >= depart)
        touched = any(v >= entry for v in after_h[k + 1:])
        if not (entry - near <= price <= ext + 0.2 * atr):
            return None
        if price >= sl:
            return None
        order = "LIMIT" if price < entry else "MARKET"
    else:
        if max(after_h) - ext < depart:
            return None
        if min(after_c) < ext:
            return None
        k = next(x for x, v in enumerate(after_h) if v - ext >= depart)
        touched = any(v <= entry for v in after_l[k + 1:])
        if not (ext - 0.2 * atr <= price <= entry + near):
            return None
        if price <= sl:
            return None
        order = "LIMIT" if price > entry else "MARKET"

    if p["first_touch_only"] and touched:
        return None

    fill = entry if order == "LIMIT" else price
    if (top and fill >= sl) or ((not top) and fill <= sl):
        return None
    risk = abs(fill - sl)
    if risk < atr * p["min_risk_atr"] or risk > atr * p["max_risk_atr"]:
        return None

    if top:
        side, tp, name = "SELL", fill - risk * p["rr"], "maksimum"
    else:
        side, tp, name = "BUY", fill + risk * p["rr"], "minimum"
    info = f"Ekstremum zona ({name} {fmt(ext)}, {kind}): {fmt(entry)}"
    if order == "LIMIT":
        info += f". Narx zonaga {abs(price - entry) / atr:.1f} ATR qoldi"
    return {"side": side, "sl": sl, "tp": tp, "level": entry,
            "entry": fill, "order": order, "info": info}


@strategy("swing_return")
def swing_return(df, price, atr):
    p = SWING
    d = df.tail(p["lookback"])
    o = d["open"].tolist()
    h = d["high"].tolist()
    l = d["low"].tolist()
    c = d["close"].tolist()
    n = len(d)
    s = p["swing_n"]
    reach = (p["max_risk_atr"] + p["near_atr"] + 0.5) * atr
    for i in range(n - 1 - s, s - 1, -1):
        # tez oldindan tekshiruv: ekstremum narxdan juda uzoq bo'lsa o'tkazib yuboramiz
        if abs(h[i] - price) <= reach:
            sig = _check(True, i, o, h, l, c, n, price, atr, p)
            if sig:
                return sig
        if abs(l[i] - price) <= reach:
            sig = _check(False, i, o, h, l, c, n, price, atr, p)
            if sig:
                return sig
    return None
