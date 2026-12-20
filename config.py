# ============================================================
# SOZLAMALAR. Faqat shu faylni o'zgartirasiz.
# ============================================================

# Kuzatiladigan juftliklar: "Ko'rinadigan nom": "Yahoo Finance kodi"
SYMBOLS = {
    "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X",
    "USDJPY": "USDJPY=X",
    "XAUUSD (Oltin)": "GC=F",
}

# Qaysi vaqt oralig'lari kuzatilsin. Mumkin: "5m", "15m", "30m", "1h", "4h", "1d"
TIMEFRAMES = ["15m", "1h", "4h"]

# Qaysi strategiyalar ishlasin. Mavjudlari: "levels", "ema_cross"
STRATEGIES = ["levels"]

# ---------------- TREND FILTRI ----------------
# True bo'lsa: o'sish trendida faqat BUY, tushish trendida faqat SELL signal beradi.
TREND_FILTER = True

# Trend EMA bilan aniqlanadi
EMA_FAST = 50
EMA_SLOW = 200

# True bo'lsa: trend bir daraja KATTA vaqt oralig'idan olinadi (aniqroq).
TREND_USE_HIGHER_TF = True
HIGHER_TF = {
    "5m": "1h",
    "15m": "1h",
    "30m": "4h",
    "1h": "4h",
    "4h": "1d",
    "1d": "1d",
}

# Trend aniq bo'lmasa (yon harakat) signal berilsinmi? False = bermaydi
ALLOW_SIDEWAYS = False

# Bir xil signal qayta-qayta kelmasligi uchun: keyingi signalgacha necha sham kutadi
COOLDOWN_BARS = 8

# ---------------- STRATEGIYA SOZLAMALARI ----------------

# "levels": ko'p tegilgan yuqori sathda SELL, pastki sathda BUY
LEVELS = {
    "lookback": 300,
    "min_touches": 3,
    "swing": 3,
    "zone_atr": 0.5,
    "near_atr": 0.3,
    "sl_atr": 1.0,
    "rr": 2.0,
}

# "ema_cross": tez EMA sekin EMA ni kesib o'tganda signal
EMA_CROSS = {
    "fast": 9,
    "slow": 21,
    "sl_atr": 1.5,
    "rr": 2.0,
}
