
# ============================================================
# SOZLAMALAR. Faqat shu faylni o'zgartirasiz.
# ============================================================

# Kuzatiladigan juftliklar: "Ko'rinadigan nom": "Yahoo Finance kodi"
# Forex juftliklari kodi: EURUSD=X, GBPUSD=X, USDJPY=X, AUDUSD=X ...
# Oltin: GC=F (oltin fyucherslari, spot XAUUSD dan bir necha dollarga farq qilishi mumkin)
SYMBOLS = {
    "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X",
    "USDJPY": "USDJPY=X",
    "XAUUSD (Oltin)": "GC=F",
}

# Qaysi vaqt oralig'lari kuzatilsin. Mumkin: "5m", "15m", "30m", "1h", "4h", "1d"
TIMEFRAMES = ["15m", "1h", "4h"]

# Qaysi strategiyalar ishlasin. Mavjudlari: "levels", "ema_cross", "impulse_zone"
# Faqat o'zingizning strategiyangiz kerak bo'lsa: STRATEGIES = ["impulse_zone"]

STRATEGIES = ["level_bounce", "swing_return", "impulse_zone", "reversal"]
# ---------------- TREND FILTRI ----------------
# True bo'lsa: o'sish trendida faqat BUY, tushish trendida faqat SELL signal beradi.
TREND_FILTER = True

# Trend EMA bilan aniqlanadi: tez EMA sekin EMA dan yuqori bo'lsa o'sish, past bo'lsa tushish
EMA_FAST = 50
EMA_SLOW = 200

# True bo'lsa: trend bir daraja KATTA vaqt oralig'idan olinadi (aniqroq).
# Masalan 15m signal uchun trend 1h dan, 1h uchun 4h dan olinadi.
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
    "lookback": 300,     # nechta oxirgi shamga qaraydi
    "min_touches": 3,    # sath kamida necha marta tegilgan bo'lsa kuchli hisoblanadi
    "swing": 3,          # cho'qqi aniqlash uchun chap/o'ng shamlar soni
    "zone_atr": 0.5,     # bir sath zonasining kengligi (ATR ga nisbatan)
    "near_atr": 0.3,     # narx sathga qancha yaqin kelganda signal (ATR ga nisbatan)
    "sl_atr": 1.0,       # stop-loss sathdan qancha uzoqda (ATR ga nisbatan)
    "rr": 2.0,           # take-profit = stop-loss masofasi x rr
}

# "ema_cross": tez EMA sekin EMA ni kesib o'tganda signal
EMA_CROSS = {
    "fast": 9,
    "slow": 21,
    "sl_atr": 1.5,
    "rr": 2.0,
}

# "impulse_zone": impuls sham boshlangan joyga narx qaytganda, impuls tomoniga kirish
IMPULSE = {
    "lookback": 120,          # nechta oxirgi shamdan impuls qidiriladi
    "min_bars_after": 3,      # impulsdan keyin kamida nechta sham o'tgan bo'lsin
    "size_mult": 2.0,         # impuls oldingi shamdan necha barobar katta (yoki yutib yuborsa)
    "min_body_atr": 1.0,      # impuls tanasi kamida shuncha ATR (mayda shamlarni o'tkazib yuboradi)
    "entry": "near",          # "near": narx birinchi tegadigan tana chekkasi, "far": narigi chekka
    "depart_atr": 1.0,        # narx zonadan kamida shuncha ATR uzoqlashgan bo'lsin
    "near_atr": 1.0,          # narx zonaga shuncha ATR yaqinlashganda signal (kutilayotgan buyruq)
    "first_touch_only": True, # faqat zonaga birinchi qaytishda signal
    "sl_buffer_atr": 0.1,     # stop-loss soyadan qo'shimcha masofa (ATR)
    "min_risk_atr": 0.3,      # stop juda yaqin bo'lsa signal bermaydi
    "max_risk_atr": 4.0,      # stop juda uzoq bo'lsa signal bermaydi
    "rr": 3.0,                # take-profit = stop masofasi x 3 (1:3)
}
