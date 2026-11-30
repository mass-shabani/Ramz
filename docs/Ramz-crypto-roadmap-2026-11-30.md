# Ramz — سند وضعیت پروژه و نقشه راه

> **نسخهٔ سند:** v1.2
> **تاریخ:** 2026-11-30
> **تغییرات نسبت به v1.1:** بروزرسانی طراحی `changes` به‌جای `change_24h` تک‌مقداری؛ گسترش‌پذیری timeframe؛ به‌روزرسانی جدول 79.9.
> **شاخه:** Phase 3 — crypto_coins (۸ از ۱۲ زیرتسک انجام، ۴ باقی‌مانده)
> **شاخه‌های تکمیل‌شده:** Phase 0 (زیرساخت)، Phase 1 (crypto_market)، Phase 2 (crypto_providers)، Phase 3 تا 79.8

---

# بخش اول — شرح وضعیت و برنامهٔ باقی‌مانده

## ۱.۱. هدف کلی پروژه

**Ramz** یک اپلیکیشن وب تحلیلی-معاملاتی کریپتوکارنسی است که بر بستر فریم‌ورک ماژولار **Massir** توسعه می‌یابد. هدف نهایی، ساخت یک سامانهٔ یکپارچه است که چهار قابلیت اصلی را در یک تجربهٔ کاربری یکپارچه ارائه دهد:

1. **اطلاعات بازار** — نمایش لیست ارزها، قیمت لحظه‌ای، تغییرات روزانه، اسپرد بین صرافی‌ها، و مرجع‌قیمت در چند ارز (USDT/RLS/USD).
2. **تحلیل بازار** — ابزارهای تحلیلی، اندیکاتورها، و نمودارهای تخصصی per-coin.
3. **سرویس ترید** — عملیات خرید/فروش (در فازهای آینده، پس از تکمیل لایهٔ داده و اعتبارسنجی).
4. **مدیریت و نظارت** — supervision و system_settings (فازهای پایانی).

## ۱.۲. رویکرد معماری

پروژه از دو قاعدهٔ تغییرناپذیر تبعیت می‌کند:

- **جدایی Service و Page** — ماژول‌های Service (بدون UI) منطق داده و سرویس‌ها را در اختیار می‌گذارند؛ ماژول‌های Page (مصرف‌کننده) UI خود را از طریق Extension System تزریق می‌کنند.
- **کاهش هزینهٔ منابع** — سرور فقط زمانی از APIها و WebSocketها استفاده می‌کند که UI فعالی وجود داشته باشد (Presence Mechanism).

## ۱.۳. وضعیت فعلی (پایان TASK 79.8)

| لایه | وضعیت | توضیح |
| :--- | :--- | :--- |
| **زیرساخت Extension** | ✅ کامل | نقاط تزریق، `KNOWN_POINTS`، `find()`، `scripts-map`، `register_content_script` |
| **crypto_market** | ✅ کامل | Service بدون UI، ۴ endpoint JSON، schema v11 |
| **crypto_providers** | ✅ کامل | ۳ provider (Nobitex/CoinGecko/FX)، Credentials CRUD |
| **crypto_coins (زیرساخت)** | ✅ کامل (79.1–79.8) | CoinsService، preferences، favorite toggle، widget، sidebar، account_settings، presence heartbeat |
| **crypto_coins (Market UI)** | 🔄 شروع نشده (79.9) | tab bar، sort، تغییر روزانه، Spread واقعی، فونت، icon، footer averages |
| **crypto_coins (routing)** | ⏳ (79.10) | ?section در URL panel |
| **crypto_coins (coin detail)** | ⏳ (79.11) | صفحه پارشیال جزئیات per-coin |
| **crypto_coins (نهایی)** | ⏳ (79.12) | end-to-end + مستندسازی + bump 1.0.0 |
| **crypto_charts** | ⏸ موکول | منتظر اعلام صریح؛ شماره فاز (80 یا 81) در آینده |
| **crypto_trading** | ⏸ | نیاز به طراحی کامل (مدل سفارش، sandbox/live) |
| **crypto_analysis** | ⏸ (اختیاری) | پس از charts |
| **supervision / system_settings** | ⏸ | Gen 3 |

**داده‌های live در حال حاضر:** ۲۸۱ coin از ۳ provider (پس از رفع مشکل شبکه در محیط).

## ۱.۴. برنامهٔ باقی‌مانده — نگاه کلان

| اولویت | فاز | هدف | اثر کاربری |
| :--- | :--- | :--- | :--- |
| **بالا** | 79.9 — Markets enhancement | tab bar، sort، تغییر روزانه، Spread، فونت، icon، footer | تجربه کامل لیست بازار |
| **متوسط** | 79.10 — ?section در URL | حفظ state صفحه panel در URL | UX ناوبری و bookmarkability |
| **متوسط** | 79.11 — Coin detail | صفحه پارشیال جزئیات per-coin (پیش‌نمایش) | مشاهده اطلاعات کامل‌تر قبل از chart |
| **بالا** | 79.12 — end-to-end + docs | تست کامل، مستندسازی، bump 1.0.0 | تثبیت فاز ۳ |
| **آینده** | Phase X — crypto_charts | نمودار، اندیکاتور، lightweight-charts | تحلیل بصری |
| **آینده** | Phase Y — crypto_trading | سفارش، ترید واقعی | معامله |
| **آینده** | Phase Z — crypto_analysis | اندیکاتورها | تحلیل خودکار |
| **آینده** | Gen 3 — supervision / system_settings | نظارت و کنترل | مدیریت سیستم |

## ۱.۵. آمادگی برای فاز بعد از 79.12

با تکمیل 79.12:
- Market به‌عنوان یک محصول کامل با tab، sort، تغییر روزانه، Spread واقعی، icon، و صفحه جزئیات آماده است.
- `CoinData.changes` (dict[provider][timeframe]) برای مصرف chart/analysis و گسترش آینده آماده است.
- Spread real (reference-based) در CoinData/aggregator پیاده شده و در chart قابل بازاستفاده است.
- ساختار changes گسترش‌پذیر است: timeframeهای جدید و providerهای جدید بدون تغییر CoinData.

### ۱.۶. ملاحظات گسترش‌پذیری
- `ProviderCoin` و `CoinData` از `changes: dict[str, Optional[float]]` استفاده می‌کنند؛ `change_24h` برای سازگاری نگه داشته شده است.
- timeframeهای جدید (`1h,7d,30d,90d,120d`) در فاز 79.11 اضافه می‌شوند.
- اضافه کردن provider جدید نیاز به تغییر ساختار داده‌ها ندارد.

---

# بخش دوم — جدول کامل فازها و تسک‌ها

## ۲.۱. فازهای تکمیل‌شده

### ۲.۱.۱. Phase 0 — زیرساخت Extension (۷ تسک + ۱ Massir) ✅

| # | عنوان | خروجی | وضعیت |
| :--- | :--- | :--- | :--- |
| 76.1 | افزودن ۲ نقطهٔ جدید | `ui.dashboard.widgets`, `ui.account_setting.sections` | ✅ |
| 76.2 | حذف `coin-watchlist` | `services.py`, `main.js` | ✅ |
| 76.3 | dashboard widget slot | `dashboard-content.html`, `user_panel/routes.py` | ✅ |
| 76.4 | `account_setting.sections` در `prepare_context` | `account_setting/routes.py` | ✅ |
| 76.5 | بلوک Connected Services | `settings.html` | ✅ |
| 76.6 | ارتقای `<ramz-sidebar>` | `sidebar.js` (پشتیبانی group) | ✅ |
| 76.7 | مستندسازی | `docs/extension-system.md` | ✅ |
| **MASSIR-NO-1** | `find(prefix, predicate, type_filter)` | `massir/core/registry.py` | ✅ |

### ۲.۱.۲. Phase 1 — crypto_market (Service، بدون UI) ✅

| # | عنوان | خروجی |
| :--- | :--- | :--- |
| 76.8 / 77.1 | اسکلت ماژول | `manifest.json`, `module.py` |
| 77.2 | migration v10 → v11 | ۴ جدول crypto |
| 77.3 | symbol_map_repository | CRUD |
| 77.4 | `create_db.v11.0.sql` | fresh install |
| 77.5 | `market_data/interfaces.py` | BaseCryptoProvider, ProviderCoin, Kline, Orderbook |
| 77.6 | `market_data/registry.py` | کشف providerها |
| 77.7 | `market_data/presence.py` | PresenceRegistry (TTL 90s) |
| 77.8 | `types.py` + `aggregator.py` | CoinData, ProviderPrice, dispersion |
| 77.9 | `market_data/poller.py` | حلقهٔ شرطی + refresh_now |
| 77.10 | `market_service/api.py` | CryptoMarketService |
| 77.11 | Presence routes | heartbeat/leave |
| 77.12 | Coins route | api/coins |
| 77.13 | Klines route | api/klines |
| 78.6-FIX | اصلاح `app_db_service` + access check | manifest/routes |

### ۲.۱.۳. Phase 2 — crypto_providers (Service + Settings UI) ✅

| # | عنوان | خروجی |
| :--- | :--- | :--- |
| 78.1 | اسکلت + فعال‌سازی `system_encryption` | manifest/module |
| 78.2 | credential_repository | CRUD |
| 78.3 | key_manager + services.py | MasterKeyManager, CredentialService |
| 78.3-FIX | manifest.requires | اصلاح |
| 78.4 | Nobitex client foundation | client, rate_limiter, symbols |
| 78.5 | Nobitex provider | provider + ثبت |
| 78.6 | CoinGecko provider | client, provider |
| 78.6-FIX | access check در crypto_market | رفع باگ امنیتی |
| 78.7 | FX provider (mock + navasan) | sources |
| 78.8 | Settings routes + extension | routes, templates |
| 78.9 | Settings templates | overview, nobitex |
| 78.9-FIX | multipart form | Content-Type aware |
| 78.9-FIX-2 | Test Connection + clear + URL section | settings.html |
| 78.9-FEATURE-DELETE | حذف credentials | routes, templates |
| 78.9-FIX-3 | masked input | CSS |

---

## ۲.۲. Phase 3 — crypto_coins (در جریان، ۸ از ۱۲ زیرتسک)

### ۲.۲.۱. زیرساخت (79.1–79.8) ✅

| # | عنوان | خروجی | وضعیت |
| :--- | :--- | :--- | :--- |
| 79.1 | اسکلت + CoinsService | manifest/module/services | ✅ |
| 79.2 | user_preference_repository | CRUD با namespace | ✅ |
| 79.3 | Routes + coins_list | api/list + partials/list | ✅ |
| 79.4 | Settings routes + template | api/settings + partials/settings | ✅ |
| 79.5 | Favorite toggle | endpoint + star UI | ✅ |
| 79.6 | Dashboard widget | top-coins-widget.js + api/summary | ✅ |
| 79.7 | Sidebar/Dashboard extensions | register_extension | ✅ |
| 79.8 | Presence heartbeat | presence.js | ✅ |

### ۲.۲.۲. بک‌فیکس‌ها و اصلاحات ساختاری (79.7.x) ✅

| # | عنوان | خروجی |
| :--- | :--- | :--- |
| 79.7.1 | فعال‌سازی resolve در `panel_view` | routes.py |
| 79.7.2 | رفع scripts-map JSON quoting | ۳ والد |
| 79.7.3 | Markets → coin list (حذف Crypto Coins extension) | panel_layout + module |
| 79.7.4a | group support در account_setting | routes + settings.html |
| 79.7.4b | Coin Settings → account_settings | routes + module |
| 79.7.4c | Migration گسترش grants | sql |
| 79.7.4d | `create_db.v11.0.sql` هم‌راستا | sql |
| 79.7.5 | رفع order type bug در register_extension | extensions.py + module.py |

### ۲.۲.۳. Markets Enhancement (79.9) — فاز کامل ⏳

**خروجی:** بازار به‌عنوان یک محصول کامل با tab، sort، تغییر روزانه، Spread واقعی، icon، و footer averages.

| # | عنوان | خروجی | تخمین |
| :--- | :--- | :--- | :--- |
| **79.9.1** | Backend: `changes` dict در `ProviderCoin` + `CoinData` + providerها | interfaces.py, types.py, nobitex/client, coingecko/client | M |
| **79.9.2** | Backend: بازنویسی Spread در aggregator (تبدیل به reference currency) | aggregator.py | M |
| **79.9.3** | Backend: serializer جدید (changes، unit، icon، footer averages) | crypto_coins/routes.py | M |
| **79.9.4** | Frontend: template coins_list.html (tab bar، sort dropdown، footer) | coins_list.html | M |
| **79.9.5** | Frontend: CSS جدید (فونت قیمت، رنگ، star size، تغییر، tab) | style.css یا inline | M |
| **79.9.6** | Frontend: JS (tab state، sort state، persist در preference) | coins_list.js + API | L |
| **79.9.7** | Frontend: tab "مورد علاقه‌ها" + fallback به "همه" اگر خالی | coins_list.js + preference | S |

**توضیح تفصیلی هر زیرتسک:**

- **79.9.1** — افزودن `changes: dict[str, Optional[float]]` به `ProviderCoin` و `CoinData.changes: dict[provider][timeframe]`. timeframe اولیه `24h`. Nobitex از `stats.dailyChange`؛ CoinGecko از `price_change_percentage_24h`. `change_24h` برای سازگاری نگه داشته می‌شود.
- **79.9.2** — بازنویسی Spread: هر provider price → تبدیل به reference currency (با fx) → محاسبه میانگین اختلاف جفتی → درصد نسبت به reference. اگر تک‌منبع، `0.0` (نه None).
- **79.9.3** — serializer: `_changes` (per provider، HTML با SVG)، `_price` (unit display)، `_icon` (icon_url یا fallback initials)، `_coin` (با لینک به detail)، footer با `_averages` (per provider).
- **79.9.4** — tab bar: "⭐ مورد علاقه‌ها" (پیش‌فرض اگر favorites غیرخالی) / "🌐 همه coinها". جدول به‌جای endpoint مستقیم، با POST + `tab` param.
- **79.9.5** — CSS: font-weight 300-400 برای قیمت، `font-feature-settings: 'tnum'`، رنگ‌های جدا (قیمت: روشن‌تر، coin name: پایه)، star: 22px، change: 11px با flex، tab bar: styling.
- **79.9.6** — JS: کلیک روی header provider → dropdown sort (پیش‌فرض/بیشترین/کمترین قیمت/بیشترین/کمترین تغییر) → ذخیره در preference (`coins.sort_state`)، state در tab.
- **79.9.7** — tab "مورد علاقه‌ها" که اگر خالی بود، server-side به "همه" fallback.

### ۲.۲.۴. Routing (79.10) ⏳

| # | عنوان | خروجی |
| :--- | :--- | :--- |
| **79.10** | ?section در URL `/panel` (مشابه account_settings) | panel_layout.html + panel_view + JS |

**خروجی:** با کلیک روی Markets، URL به `?section=markets` تغییر می‌کند؛ reload صفحه همان section را باز می‌کند؛ back/forward مرورگر کار می‌کند.

### ۲.۲.۵. Coin Detail (79.11) ⏳

| # | عنوان | خروجی |
| :--- | :--- | :--- |
| **79.11** | صفحه پارشیال جزئیات per-coin (پیش‌نمایش) با `changes` | route + template + JS |

**خروجی:** کلیک روی آیکن/نام coin در لیست → `/panel?section=coin&canonical=BTC` → صفحه پارشیال با اطلاعات کامل‌تر (قیمت هر provider، `changes` per timeframe، Spread، اطلاعات پایه). timeframeهای `1h,7d,30d,90d,120d` در این فاز اضافه می‌شوند.

### ۲.۲.۶. نهایی‌سازی (79.12) ⏳

| # | عنوان | خروجی |
| :--- | :--- | :--- |
| **79.12** | تست end-to-end + مستندسازی + bump 1.0.0 | docs/crypto-coins.md + تست + manifest |

**خروجی:**
- `docs/crypto-coins.md` (معماری، API، preference keys، tab/sort state).
- تست کامل: login → markets → tab switch → sort per provider → favorite toggle → click coin → detail → back → account_settings → coin settings.
- پاک‌سازی `coins_icon` بلااستفاده در `module.py`.
- bump `crypto_coins` به `1.0.0`.

---

## ۲.۳. Phase 4+ (پس از 79.12، منتظر اعلام)

| فاز | عنوان | تخمین |
| :--- | :--- | :--- |
| **80 یا 81** | crypto_charts | ~۱۰ تسک |
| **82** | crypto_trading | ~۹ تسک |
| **83** | crypto_analysis (اختیاری) | ~۷ تسک |
| **Gen 3a** | supervision | ~۵ تسک |
| **Gen 3b** | system_settings | ~۷ تسک |

**نکته:** شماره فاز charts (80 یا 81) در زمان شروع توسط کاربر اعلام می‌شود.

---

## ۲.۴. جدول خلاصهٔ فازها

| فاز | شماره | تعداد | وضعیت | تحویل کلیدی |
| :--- | :--- | :--- | :--- | :--- |
| **Phase 0** | 76.x | ۸ | ✅ | Extension System |
| **Phase 1** | 76.8, 77.x | ۱۵ | ✅ | crypto_market Service |
| **Phase 2** | 78.x | ۱۶ | ✅ | ۳ provider + Credentials |
| **Phase 3 (infra)** | 79.1–79.8 | ۸ | ✅ | زیرساخت crypto_coins |
| **Phase 3 (fix)** | 79.7.x | ۸ | ✅ | اصلاحات ساختاری |
| **Phase 3 (market)** | 79.9.x | ۷ | ⏳ | Market enhancement (changes dict) |
| **Phase 3 (routing)** | 79.10 | ۱ | ⏳ | ?section در URL |
| **Phase 3 (detail)** | 79.11 | ۱ | ⏳ | Coin detail page |
| **Phase 3 (final)** | 79.12 | ۱ | ⏳ | تست + docs + bump |
| **Phase X (charts)** | 80/81 | ~۱۰ | ⏸ | منتظر اعلام |
| **Phase Y (trading)** | 82 | ~۹ | ⏸ | — |
| **Phase Z (analysis)** | 83 | ~۷ | ⏸ | — |
| **Gen 3a** | 84 | ~۵ | ⏸ | supervision |
| **Gen 3b** | 85 | ~۷ | ⏸ | system_settings |
| **جمع** | — | **~۱۰۰** | **۵۵ انجام (۵۵٪)** | — |

---

## ۲.۵. قدم بلافاصله بعدی

**TASK 79.9.1** — افزودن `changes: dict[str, Optional[float]]` به `ProviderCoin` و گسترش `CoinData.changes`، پیاده‌سازی در دو provider (Nobitex + CoinGecko).

- **پیش‌نیاز:** تأیید وجود/نبود فیلد تغییرات در `ProviderCoin` فعلی + نحوهٔ استخراج از پاسخ Nobitex/CoinGecko.
- **خروجی:** `ProviderCoin.changes` و `CoinData.changes: dict[provider][timeframe]` (timeframe اولیه `24h`)، با نگهداری `change_24h` برای سازگاری.
- **پس از آن:** 79.9.2 (Spread) روی این داده سوار می‌شود.

---

**آخرین آپدیت:** پایان TASK 79.7.5 — فاز ۳ در آستانهٔ ورود به Market enhancement (79.9).
**مرجع همراه:** `task-prompt.v2.0.md`، سورس Ramz + massir.