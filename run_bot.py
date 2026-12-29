# Botni ishga tushiruvchi fayl: strategiyalarni ro'yxatga qo'shadi, spot narx ulaydi, keyin main.py ni ishlatadi.
import level_bounce  # noqa: F401
import swing_strategy  # noqa: F401
import reversal  # noqa: F401
import main
import spot_gold

if __name__ == "__main__":
    spot_gold.install(main)
    main.main()
