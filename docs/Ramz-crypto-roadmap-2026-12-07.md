# Ramz — سند وضعیت پروژه و نقشه راه

> **نسخهٔ سند:** v2.0
> **تاریخ:** 2026-12-07
> **تغییرات نسبت به v1.2:**
> - **Phase 3 (crypto_coins / Markets) رسماً تکمیل شد** — همهٔ زیرتسک‌های اصلی (79.1–79.14) و FIXهای میانی.
> - **Phase 80** (SVG icons refactor در `template_service`) و **Phase 81** (crypto_charts) به عنوان فازهای بعدی مشخص شدند؛ زمان شروع منتظر اعلام کاربر.
> - فازهای بعدی (crypto_trading، crypto_analysis، supervision، system_settings) به **نسخه‌های بعدی** منتقل شدند (TBD).
> **شاخه:** Phase 3 کامل — آمادهٔ ورود به Phase 80 یا Phase 81

---

# بخش اول — وضعیت و برنامه

## ۱.۱. هدف کلی

**Ramz** یک اپلیکیشن وب تحلیلی-معاملاتی کریپتوکارنسی است که بر بستر فریم‌ورک ماژولار **Massir** توسعه می‌یابد. هدف نهایی، ساخت یک سامانهٔ یکپارچه است که چهار قابلیت اصلی را در یک تجربهٔ کاربری یکپارچه ارائه دهد:

1. **اطلاعات بازار** — لیست ارزها، قیمت لحظه‌ای، تغییرات روزانه، اسپرد بین صرافی‌ها، مرجع‌قیمت در چند ارز.
2. **تحلیل بازار** — ابزارهای تحلیلی، اندیکاتورها، و نمودارهای تخصصی per-coin.
3. **سرویس ترید** — عملیات خرید/فروش (در فازهای آینده).
4. **مدیریت و نظارت** — supervision و system_settings (فازهای پایانی).

## ۱.۲. رویکرد معماری

پروژه از دو قاعدهٔ تغییرناپذیر تبعیت می‌کند:

- **جدایی Service و Page** — ماژول‌های Service (بدون UI) منطق داده را ارائه می‌دهند؛ ماژول‌های Page UI خود را از طریق Extension System تزریق می‌کنند.
- **کاهش هزینهٔ منابع** — سرور فقط زمانی از APIها و WebSocketها استفاده می‌کند که UI فعالی وجود داشته باشد (Presence Mechanism).

## ۱.۳. وضعیت فعلی (پایان Phase 3)

**ماژول‌های فعال (۱۹ ماژول):**

| گروه | ماژول‌ها | سرویس اصلی |
|------|---------|-----------|
| **Massir system** (۴) | `system_logger`, `network_fastapi`, `system_database`, `system_encryption` | `core_logger`, `http_api`, `database_service`, `encryption_api` |
| **Ramz infrastructure** (۶) | `template_service`, `db_manager`, `message_view`, `route_manager`, `ui_components`, `server_manager` | `template_service`, `app_db_service`, ... |
| **Ramz pages** (۶) | `user_panel`, `user_profile`, `account_setting`, `admin_panel`, `auth`, `home` | `panel_service`, `admin_panel_service`, `auth_service`, ... |
| **Crypto** (۳) | `crypto_market`, `crypto_providers`, `crypto_coins` | `crypto_market_service`, `crypto_credentials_service`, `crypto_coins_service` |

**نسخه‌های نهایی Phase 3:**

| ماژول | نسخه |
|-------|------|
| `crypto_coins` | **`1.3.0`** |
| `crypto_market` | **`1.0.1`** |
| `crypto_providers` | **`1.0.0`** (API frozen) |
| `user_panel` | **`2.3.0`** |
| `ui_components` | **`1.2.2`** |
| Massir | `0.2.0 Alpha` |

**Schema:** v11.0 + migration v11.1 (extend crypto grants به `limit-user` و `user`)

**داده‌های live:** ~۲۹۰ coin از ۳ provider (Nobitex، CoinGecko، FX)

## ۱.۴. برنامهٔ باقی‌مانده

| اولویت | فاز | هدف | وضعیت |
| :--- | :--- | :--- | :--- |
| **بالا** | **Phase 80 — SVG icons refactor** | منتقل کردن SVG icons به `template_service` و تزریق از کد | ⏸ منتظر اعلام |
| **بالا** | **Phase 81 — crypto_charts** | نمودار candlestick، اندیکاتور، تنظیمات، `fetch_klines` providers | ⏸ منتظر اعلام |
| **TBD** | Phase های بعدی | trading، analysis، supervision، system_settings | ⏸ نسخه‌های بعدی |

**نکته:** زمان و ترتیب شروع Phase 80 و 81 توسط کاربر اعلام می‌شود. فازهای 82+ فعلاً تعریف نشده‌اند و ممکن است در نسخه‌های بعدی ارائه شوند.

## ۱.۵. آمادگی برای Phase 80 (SVG icons refactor)

- **Phase 3 کاملاً بسته شده** — هیچ زیرتسک معلقی در کد نیست.
- **SVG icons فعلی پراکنده‌اند** در:
  - `crypto_coins/module.py` (`settings_icon`)
  - `user_panel/templates/panel_layout.html` (menu item icons)
  - `crypto_coins/templates/partials/*.html` (card icons، tab icons)
  - `crypto_providers/templates/partials/*.html`
  - `admin_panel/templates/*.html`
  - `account_setting/templates/*.html`
- **`template_service` فعلی** فقط `register_template_directory`، `register_module_static_directory`، و `render` دارد — بدون قابلیت SVG injection.

## ۱.۶. آمادگی برای Phase 81 (crypto_charts)

- **`crypto_market_service.get_klines`** از Phase 1 live است (`POST /crypto/market/api/klines/{symbol}`) — ولی providers `fetch_klines` را پیاده نکرده‌اند (stub).
- **`CoinData.changes`** dict آماده برای timeframeهای بیشتر (1h، 7d، 30d، 90d، 120d).
- **`crypto_providers`** پایدار (API frozen در `1.0.0`) — افزودن `CAP_KLINES` به interface نیازی به bump major نخواهد داشت.
- **الگوی settings UI** (`coins_settings.html` + content-scripts) قابل بازاستفاده در `charts_settings.html`.
- **`lightweight-charts`** یا چارت سفارشی — تصمیم در زمان شروع Phase 81.

## ۱.۷. ملاحظات گسترش‌پذیری

- **provider جدید** — پیاده‌سازی `BaseCryptoProvider`، ثبت در `module.py` — بدون تغییر CoinData.
- **timeframe جدید (1h، 7d، ...)** — افزودن کلید به `changes` dict — بدون تغییر UI.
- **ارز فیات جدید** — گسترش `_QUOTE_UNITS` در `crypto_coins/routes.py` + fx provider.
- **جفت crypto/crypto** — `canonical` فعلاً تک‌سطح است؛ گسترش به `BaseQuote` در آینده.

---

# بخش دوم — جدول کامل فازها

## ۲.۱. Phase 0 — زیرساخت Extension ✅

**۸ تسک (76.1–76.7 + MASSIR-NO-1):**
- `KNOWN_POINTS` گسترش‌یافته
- `register_extension` / `register_content_script` API
- `scripts-map` در `content-container`
- `find()` در `ModuleRegistry`

**تحویل:** Extension System با ۹ نقطه تزریق.

## ۲.۲. Phase 1 — crypto_market Service ✅

**۱۵ تسک (76.8–77.13 + 78.6-FIX):**
- ۴ endpoint JSON (presence، coins، klines)
- `BaseCryptoProvider` interface
- `ProviderRegistry`، `PresenceRegistry`، `Aggregator`، `MarketPoller`
- Schema v11 (۴ جدول crypto)

**تحویل:** crypto_market Service با data layer کامل.

## ۲.۳. Phase 2 — crypto_providers ✅

**۱۶ تسک (78.1–78.9 + ۵ fix + ۱ feature):**
- ۳ provider live (Nobitex، CoinGecko، FX)
- Credentials CRUD (AES-256-GCM)
- Settings UI در account_setting
- Test Connection (با password confirm)

**تحویل:** ۳ provider + Credentials + Settings UI.

## ۲.۴. Phase 3 — crypto_coins (Markets) ✅

**همهٔ زیرتسک‌های اصلی و FIXهای میانی تکمیل:**

### زیرساخت (79.1–79.8)
- CoinsService، UserPreferenceRepository (namespace `coins`)
- `/api/list`، `/partials/list`
- `/api/settings`، `/api/settings/save`، `/partials/settings`
- favorite toggle + star UI
- dashboard widget (`top-coins-widget` + `/api/summary`)
- sidebar/dashboard extensions (`ui.sidebar.items`، `ui.dashboard.widgets`)
- presence heartbeat (`presence.js`)

### بک‌فیکس‌ها و اصلاحات ساختاری (79.7.1–79.7.5)
- `panel_view` resolve fix (ui.sidebar.items، ui.dashboard.widgets)
- `scripts-map` JSON quoting (دابل → تک کوت)
- Markets menu → coin list (حذف Crypto Coins extension)
- group support در `account_setting.sections`
- Coin Settings → account_settings (انتقال)
- migration v11.1 (extend grants: `limit-user`، `user`)
- `create_db.v11.0.sql` align
- `register_extension` order type bug

### تکامل Spread (79.9.2 + 79.6-FIX-2..5)
- نسل ۱: reference-implied conversion (tautology → 0)
- نسل ۲: external fx (mock static → ~۱۰۸٪ artifact)
- نسل ۳: pair-wise، provider-implied، peg، fx fallback
- بازار-محور: `_derive_market_fx_usd_rls` (median from cross-coin)

### Markets Enhancement (79.9.1–79.9.7 + 4 FIX)
- `changes: dict[timeframe]` در ProviderCoin/CoinData
- serializer جدید: changes، unit ($/₮/ریال/تتر/BTC)، icon، footer averages
- tab bar (Favorites/All Coins) با sticky state در preference
- sort per column (`price_desc/asc`، `change_desc/asc`، default)
- `_loadScript` cache fix (fetch + inline)
- event delegation برای sort headers
- single-column sort
- سرور echo برای sort

### Routing (79.10)
- `?section=` در URL (`panel_view` + `panel_layout.html`)
- back/forward AJAX navigation
- Coin Detail URL routing

### Coin Detail (79.11.1)
- صفحه detail (reference grid، spread by quote، pair spreads، providers)
- favorite در detail
- `_serialize_coin_detail` helper

### UI Polish (79.12a–79.12j)
- Volume units (base asset، USD)
- Market tabs (Cryptocurrency/Fiat)
- Card menu-header restyle + dynamic subtitle
- Coin picker (backend + dropdown + search + nav)
- Picker روی icon coin detail
- position fix برای `display: contents`
- last-opened preference + endpoint
- Default resolve chain (last-opened → first from picker)
- Back to Markets AJAX + card title/subtitle dynamic
- URL sync + sidebar sync (URL-as-source-of-truth)

### Docs & Cleanup (79.13a–79.13b + 79.14)
- `docs/crypto-coins.md` (~۳۲۰ خط)
- حذف `coins_icon` بلااستفاده از `module.py`
- حذف ۳ تابع dead code از `aggregator.py` (`_dispersion`، `_dispersion_converted`، `_convert_price_to_quote`، ~۱۷۵ خط)

**تحویل:** Markets کامل (tab، sort، changes، spread، picker، coin detail، AJAX nav) + مستندسازی + cleanup.

## ۲.۵. Phase 80 — SVG icons refactor ⏸

**هدف:** منتقل کردن SVG icons از کدهای پراکنده به `template_service` و تزریق از طریق API.

**انگیزه:**
- SVG icons فعلاً در ۱۰+ فایل inline تکرار می‌شوند (menu items، card icons، tab icons، settings icons، ...).
- هر تغییر در یک icon باید در چند فایل تکرار شود.
- استایل icon (stroke-width، class) باید در هر محل تکرار شود.

**رویکرد پیشنهادی:**
- یک "SVG icon registry" در `template_service` (یا ماژول جدید `svg_icons`).
- API برای ثبت icon (`register_icon(name, svg)`).
- Jinja helper برای درج icon (`{{ svg_icon("coins") }}`).
- Helper در routes برای استفاده در `serialize_*` (`_icon_html("coins")`).
- تک‌تک ماژول‌ها iconهای خود را در `module.start()` ثبت می‌کنند.

**⚠️ زیرتسک‌های تفصیلی در زمان شروع Phase 80 طراحی می‌شوند.**

## ۲.۶. Phase 81 — crypto_charts ⏸

**هدف:** صفحه چارت per-coin با candlestick، اندیکاتورها، و تنظیمات.

**قابلیت‌های مورد انتظار:**
- صفحه detail با چارت candlestick (`<ramz-chart>` Web Component)
- intervalهای قابل انتخاب (5m، 15m، 1h، 4h، 1d)
- تنظیمات per-user (default interval، theme)
- اتصال از Markets به chart (کلیک روی symbol → chart)
- providerها `fetch_klines` را پیاده می‌کنند (Nobitex، CoinGecko)
- lightweight-charts یا چارت سفارشی — تصمیم در زمان شروع
- overlay layer برای اندیکاتورهای آینده
- احتمالاً timeframeهای بیشتر (1h، 7d، 30d، 90d، 120d)

**⚠️ زیرتسک‌های تفصیلی در زمان شروع Phase 81 طراحی می‌شوند.**

## ۲.۷. فازهای بعدی — TBD

فازهای باقی‌مانده (بدون ترتیب و زمان قطعی):

- **crypto_trading** — ترید واقعی با authenticated providers (نیاز به طراحی کامل: مدل سفارش، sandbox/live، audit)
- **crypto_analysis** — اندیکاتورها و سیگنال‌ها (پس از charts)
- **supervision (Gen 3a)** — audit log viewer، health monitoring
- **system_settings (Gen 3b)** — module management، backup، restart، key rotation
- **paper trading / backtesting** — توسعه مجزا با roadmap مستقل

**این فازها ممکن است در نسخه‌های بعدی Ramz ارائه شوند.**

## ۲.۸. جدول خلاصهٔ فازها

| فاز | زیرتسک | وضعیت | تحویل کلیدی |
| :--- | :--- | :--- | :--- |
| **Phase 0** | 76.1–76.7 + MASSIR | ✅ | Extension System |
| **Phase 1** | 76.8، 77.x | ✅ | crypto_market Service |
| **Phase 2** | 78.x | ✅ | ۳ provider + Credentials |
| **Phase 3** | 79.1–79.14 | ✅ | Markets + Coin Detail + Picker + Spread |
| **Phase 80** | TBD | ⏸ | SVG icons refactor |
| **Phase 81** | TBD | ⏸ | crypto_charts |
| **Phase 82+** | TBD | ⏸ | نسخه‌های بعدی |

## ۲.۹. نسخه‌های پایانی Phase 3

| ماژول | نسخه |
|-------|------|
| `crypto_coins` | **`1.3.0`** |
| `crypto_market` | **`1.0.1`** |
| `crypto_providers` | **`1.0.0`** |
| `user_panel` | **`2.3.0`** |
| `ui_components` | **`1.2.2`** |
| Massir | `0.2.0 Alpha` |

---

## قدم بلافاصله بعدی

**منتظر اعلام کاربر برای شروع Phase 80 یا Phase 81.**

اگر Phase 80 اول شروع شود:
- SOURCE-QUERY برای شناسایی همه SVG icons در کد
- طراحی API `template_service` برای ثبت و تزریق icon
- migration گام‌به‌گام ماژول‌ها

اگر Phase 81 اول شروع شود:
- SOURCE-QUERY برای کد فعلی `fetch_klines`، `Kline` interface، و `crypto_market/api/klines`
- تصمیم درباره lightweight-charts یا چارت سفارشی
- طراحی `<ramz-chart>` component

---

**آخرین آپدیت:** پایان TASK 79.14 — Phase 3 کامل، همه‌چیز بسته.
**مرجع همراه:** `task-prompt.v3.0.md`، `docs/crypto-coins.md`، سورس Ramz + massir.