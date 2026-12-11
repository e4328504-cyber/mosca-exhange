import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import time
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qsl

from aiogram import Bot, Dispatcher
from aiogram.filters import Command, CommandStart
from aiogram.types import BotCommand, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from typing import Literal

load_dotenv()
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
log = logging.getLogger("mosca")

ROOT = Path(__file__).resolve().parent.parent
DB = os.getenv("DATABASE_PATH", str(ROOT / "mosca.sqlite3"))
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip()
SUPPORT_URL = os.getenv("SUPPORT_URL", "https://t.me/mosca67_supportbot").strip()
ADMIN_IDS = {9077590771} | {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}
ADMIN_KEY = os.getenv("ADMIN_KEY", "").strip()
BOT = Bot(BOT_TOKEN) if BOT_TOKEN else None
DP = Dispatcher()

TRON_RE = re.compile(r"^T[1-9A-HJ-NP-Za-km-z]{33}$")

# Live USDT/RUB reference from Rapira, calibrated to MOSCA's target spread.
RAPIRA_RATES_URL = "https://api.rapira.net/open/market/rates"
RATE_REFRESH_SECONDS = 60
RATE_PRICE_OFFSET = float(os.getenv("RATE_PRICE_OFFSET", "0.30"))
RATE_SPREAD = float(os.getenv("RATE_SPREAD", "0.50"))
_market_rate_cache = {"checked_at": 0, "mid": None}


def refresh_market_rates(force: bool = False):
    now = time.time()
    if not force and now - _market_rate_cache["checked_at"] < RATE_REFRESH_SECONDS:
        return
    try:
        request = urllib.request.Request(
            RAPIRA_RATES_URL,
            headers={"User-Agent": "MOSCA-Exchange/1.0", "Accept": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=8) as response:
            payload = json.loads(response.read().decode("utf-8"))
        if payload.get("code") != 0 or payload.get("message") != "SUCCESS":
            raise ValueError("Rapira returned an unsuccessful market response")
        market = next(
            (item for item in payload.get("data", []) if item.get("symbol") == "USDT/RUB"),
            None,
        )
        if not market:
            raise ValueError("Rapira response does not contain USDT/RUB")
        ask = float(market["askPrice"])
        bid = float(market["bidPrice"])
        if not (0 < bid <= ask < 100000):
            raise ValueError("Invalid Rapira USDT/RUB bid/ask")
        market_mid = (ask + bid) / 2
        calibrated_mid = market_mid + RATE_PRICE_OFFSET
        buy = f"{calibrated_mid + RATE_SPREAD:.2f}"
        sell = f"{max(0.01, calibrated_mid - RATE_SPREAD):.2f}"
        conn = db()
        conn.execute(
            "UPDATE rates SET buy=?, sell=?, updated_at=? WHERE id=1",
            (buy, sell, int(now)),
        )
        conn.commit()
        conn.close()
        _market_rate_cache.update({"checked_at": now, "mid": market_mid})
        log.info(
            "USDT/RUB refreshed via Rapira: bid=%s ask=%s mid=%s offset=%s spread=%s buy=%s sell=%s",
            bid, ask, market_mid, RATE_PRICE_OFFSET, RATE_SPREAD, buy, sell,
        )
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError, urllib.error.URLError) as exc:
        log.error("Rapira USDT/RUB refresh failed; retaining last saved rates: %s", exc)
        _market_rate_cache["checked_at"] = now


def current_rates():
    refresh_market_rates()
    conn = db()
    row = conn.execute("SELECT buy, sell, updated_at FROM rates WHERE id=1").fetchone()
    conn.close()
    return dict(row)


def db():
    Path(DB).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tg_id INTEGER NOT NULL,
        username TEXT,
        side TEXT NOT NULL,
        amount REAL NOT NULL,
        full_name TEXT NOT NULL,
        wallet TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'new',
        created_at INTEGER NOT NULL
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS rates (
        id INTEGER PRIMARY KEY CHECK(id=1),
        buy TEXT NOT NULL,
        sell TEXT NOT NULL,
        updated_at INTEGER NOT NULL
    )""")
    conn.execute("INSERT OR IGNORE INTO rates VALUES(1, '—', '—', ?)", (int(time.time()),))
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(orders)").fetchall()}
    if "public_id" not in columns:
        conn.execute("ALTER TABLE orders ADD COLUMN public_id INTEGER")
    if "request_key" not in columns:
        conn.execute("ALTER TABLE orders ADD COLUMN request_key TEXT")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_request_key ON orders(request_key) WHERE request_key IS NOT NULL")
    conn.execute("""CREATE TABLE IF NOT EXISTS sell_wallet_reservations (
        wallet TEXT PRIMARY KEY, order_id INTEGER NOT NULL UNIQUE, reserved_at INTEGER NOT NULL
    )""")
    conn.commit()
    return conn


def db_rate(field: str):
    conn = db()
    row = conn.execute("SELECT buy, sell FROM rates WHERE id=1").fetchone()
    conn.close()
    return row[field]


def validate_init_data(raw: str):
    if not BOT_TOKEN:
        raise HTTPException(503, "Бот ещё не настроен")
    pairs = dict(parse_qsl(raw, keep_blank_values=True))
    received_hash = pairs.pop("hash", None)
    if not received_hash:
        raise HTTPException(401, "Нет подписи Telegram")
    data_check = "\n".join(f"{key}={value}" for key, value in sorted(pairs.items()))
    secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    expected_hash = hmac.new(secret_key, data_check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_hash, received_hash):
        raise HTTPException(401, "Неверная подпись Telegram")
    try:
        auth_date = int(pairs.get("auth_date", "0"))
    except ValueError:
        raise HTTPException(401, "Неверная дата авторизации")
    if time.time() - auth_date > 86400 or auth_date > time.time() + 60:
        raise HTTPException(401, "Сессия Telegram истекла")
    try:
        user = json.loads(pairs["user"])
        if not isinstance(user.get("id"), int):
            raise ValueError("missing user id")
        return user
    except (KeyError, ValueError, TypeError, json.JSONDecodeError):
        raise HTTPException(401, "Не удалось прочитать пользователя Telegram")


def current_user(init_data: str):
    if not init_data:
        raise HTTPException(401, "Откройте приложение через Telegram")
    return validate_init_data(init_data)


def require_admin(key: str):
    if not ADMIN_KEY or not secrets.compare_digest(key, ADMIN_KEY):
        raise HTTPException(403, "Доступ запрещён")


class OrderIn(BaseModel):
    side: Literal["buy", "sell"]
    amount: float = Field(default=0, ge=0, le=100000000)
    last_name: str = Field(min_length=1, max_length=80)
    first_name: str = Field(min_length=1, max_length=80)
    middle_name: str = Field(default="", max_length=80)
    wallet: str | None = Field(default=None, min_length=34, max_length=34)
    request_key: str | None = Field(default=None, min_length=16, max_length=80, pattern=r"^[A-Za-z0-9._:-]+$")


class RateIn(BaseModel):
    buy: str = Field(min_length=1, max_length=32)
    sell: str = Field(min_length=1, max_length=32)


class OrderStatusIn(BaseModel):
    status: Literal["new", "processing", "completed", "cancelled"]


class AssignSellWalletIn(BaseModel):
    wallet: str = Field(min_length=34, max_length=34)


@DP.message(CommandStart())
async def start(message: Message):
    # Always show the requested welcome text and menu, even if WEBAPP_URL
    # is missing from the Render environment. In that case the Обмен button
    # gives a clear setup message instead of suppressing the entire menu.
    exchange_button = (
        InlineKeyboardButton(text="Обмен", web_app=WebAppInfo(url=WEBAPP_URL))
        if WEBAPP_URL
        else InlineKeyboardButton(text="Обмен", callback_data="show_exchange_unavailable")
    )
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [exchange_button],
        [InlineKeyboardButton(text="📊 Курсы", callback_data="show_rates"),
         InlineKeyboardButton(text="🤖 О нас", callback_data="show_about")],
        [InlineKeyboardButton(text="✅ AML проверка кошелька", callback_data="show_aml")],
        [InlineKeyboardButton(text="🛠 Связаться с нами", callback_data="show_support")],
        [InlineKeyboardButton(text="🔎 Как нас найти", callback_data="show_location")],
    ])
    await message.answer(
        "Добро пожаловать в Mosca!\n\n"
        "📍 Москва, Пресненская набережная 12, Башня Федерация. Восток, этаж 11\n\n"
        "📅 Мы работаем для вас 24/7. Без обеда и выходных.\n\n"
        "💵 Мы работаем только за наличные рубли.\n\n"
        "💹 Самый низкий курс на покупку USDT и лучший курс покупки USDT в Москве.\n\n"
        "🤑 Отсутствие каких либо комиссии на покупку и продажу USDT\n\n"
        "Для покупки USDT нажмите на кнопку \"Обмен\".",
        reply_markup=keyboard
    )


@DP.callback_query(lambda query: query.data == "show_exchange_unavailable")
async def exchange_unavailable_callback(query: CallbackQuery):
    await query.message.answer("Приложение обмена временно не настроено. Напишите @Mosca67_supportbot.")
    await query.answer()


@DP.callback_query(lambda query: query.data == "show_rates")
async def rates_callback(query: CallbackQuery):
    row = current_rates()
    await query.message.answer(
        "Курс обмена рублей на USDT:\n\n"
        f"Купить 1 USDT = {row['buy']} RUB\n"
        f"Продать 1 USDT = {row['sell']} RUB\n\n"
        "*данный курс является биржевым и меняется каждую минуту.\n\n"
        "Комиссия 4$ за вывод USDT в сети Tron.\n\n"
        "Для получения пропуска к нам в офис и покупки USDT, вам нужно создать заявку - нажмите на кнопку \"Обмен\"",
        parse_mode="Markdown"
    )
    await query.answer()


@DP.callback_query(lambda query: query.data == "show_about")
async def about_callback(query: CallbackQuery):
    await query.message.answer(
        "🤖 О нас\n\n"
        "Добро пожаловать в наш бот для обмена криптовалюты!\n\n"
        "💰 Мы занимаемся обменом криптовалют более 3х лет.\n\n"
        "📅 Мы работаем для вас 24/7.\n\n"
        "💵 Мы работаем только за наличные рубли.\n\n"
        "💹 У нас вы можете купить USDT без комиссии по самому лучшему курсу в Москве.\n\n"
        "Комиссия 3$ за вывод USDT в сети Tron.\n\n"
        "Наш адрес: Москва, Пресненская набережная 12, Башня Федерация. Восток, этаж 11\n\n"
        "Для получения пропуска к нам в офис и покупки USDT, вам нужно создать заявку через приложение"
    )
    await query.answer()


@DP.callback_query(lambda query: query.data == "show_aml")
async def aml_callback(query: CallbackQuery):
    await query.message.answer("⛔️ AML-проверка кошельков временно недоступна — технические работы.")
    await query.answer()


@DP.callback_query(lambda query: query.data == "show_support")
async def support_callback(query: CallbackQuery):
    await query.message.answer(
        "Наши операторы на связи 24/7 и готовы ответить на любые ваши вопросы.\n\n"
        "Для связи с нами напишите  - @Mosca67_supportbot\n\n"
        "Для получения пропуска к нам в офис и покупки USDT, вам нужно создать заявку - нажмите на кнопку \"Обмен\""
    )
    await query.answer()


@DP.callback_query(lambda query: query.data == "show_location")
async def location_callback(query: CallbackQuery):
    await query.message.answer(
        "Инструкция, как пройти в наш офис, находится по ссылке ниже 👇\n"
        "Инструкция (https://teletype.in/@mssk/office)"
    )
    await query.answer()


@DP.message(Command("admin"))
async def admin_command(message: Message):
    user_id = message.from_user.id if message.from_user else 0
    if user_id not in ADMIN_IDS:
        await message.answer("Доступ запрещён.")
        return

    rates = current_rates()
    conn = db()
    total = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    statuses = conn.execute(
        "SELECT status, COUNT(*) AS amount FROM orders GROUP BY status ORDER BY status"
    ).fetchall()
    recent = conn.execute(
        "SELECT id, side, amount, status FROM orders ORDER BY id DESC LIMIT 5"
    ).fetchall()
    conn.close()

    bot_info = await message.bot.get_me()
    status_lines = [f"• {row['status']}: {row['amount']}" for row in statuses]
    recent_lines = [
        f"№{row['id']} · {'Покупка' if row['side'] == 'buy' else 'Продажа'} · "
        f"{row['amount']:g} · {row['status']}"
        for row in recent
    ]
    await message.answer(
        "🔐 Панель администратора MOSCA\n\n"
        f"Ваш Telegram ID: {user_id}\n"
        "Права администратора: подтверждены\n"
        f"Бот: @{bot_info.username or 'без username'} (ID {bot_info.id})\n"
        f"Токен задан в запущенном экземпляре: {'да' if BOT else 'нет'}\n\n"
        f"Курс покупки: {rates['buy']} RUB\n"
        f"Курс продажи: {rates['sell']} RUB\n"
        f"Время обновления курса (Unix): {rates['updated_at']}\n\n"
        f"Всего заявок: {total}\n"
        + ("\n".join(status_lines) if status_lines else "Заявок пока нет.")
        + "\n\nПоследние заявки:\n"
        + ("\n".join(recent_lines) if recent_lines else "Нет заявок.")
    )


@DP.message(Command("help"))
async def help_command(message: Message):
    await message.answer(
        "Команды MOSCA:\n"
        "/start — открыть меню и приложение\n"
        "/rates — актуальные курсы\n"
        "/orders — мои заявки\n"
        "/support — связь с поддержкой\n"
        "/about — информация о сервисе"
    )


@DP.message(Command("rates"))
async def rates_command(message: Message):
    row = current_rates()
    await message.answer(
        "Курс обмена рублей на USDT:\n\n"
        f"Купить 1 USDT = {row['buy']} RUB\n"
        f"Продать 1 USDT = {row['sell']} RUB\n\n"
        "*данный курс является биржевым и меняется каждую минуту.\n\n"
        "Комиссия 4$ за вывод USDT в сети Tron.\n\n"
        "Для получения пропуска к нам в офис и покупки USDT, вам нужно создать заявку - нажмите на кнопку \"Обмен\"",
        parse_mode="Markdown"
    )


@DP.message(Command("orders"))
async def orders_command(message: Message):
    conn = db()
    rows = conn.execute(
        "SELECT id, side, amount, status, created_at FROM orders WHERE tg_id=? ORDER BY id DESC LIMIT 10",
        (message.from_user.id,)
    ).fetchall()
    conn.close()
    if not rows:
        await message.answer("У вас пока нет заявок.")
        return
    lines = [
        f"№{row['id']} · {'Покупка' if row['side'] == 'buy' else 'Продажа'} · "
        f"{row['amount']:g} · статус: {row['status']}"
        for row in rows
    ]
    await message.answer("Ваши последние заявки:\n" + "\n".join(lines))


@DP.message(Command("support"))
async def support_command(message: Message):
    await message.answer(
        "Наши операторы на связи 24/7 и готовы ответить на любые ваши вопросы.\n\n"
        "Для связи с нами напишите  - @Mosca67_supportbot\n\n"
        "Для получения пропуска к нам в офис и покупки USDT, вам нужно создать заявку - нажмите на кнопку \"Обмен\""
    )


@DP.message(Command("about"))
async def about_command(message: Message):
    await message.answer(
        "🤖 О нас\n\n"
        "Добро пожаловать в наш бот для обмена криптовалюты!\n\n"
        "💰 Мы занимаемся обменом криптовалют более 3х лет.\n\n"
        "📅 Мы работаем для вас 24/7.\n\n"
        "💵 Мы работаем только за наличные рубли.\n\n"
        "💹 У нас вы можете купить USDT без комиссии по самому лучшему курсу в Москве.\n\n"
        "Комиссия 3$ за вывод USDT в сети Tron.\n\n"
        "Наш адрес: Москва, Пресненская набережная 12, Башня Федерация. Восток, этаж 11\n\n"
        "Для получения пропуска к нам в офис и покупки USDT, вам нужно создать заявку через приложение"
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    conn = db()
    conn.close()
    if BOT:
        try:
            # The Telegram bot is managed by the external bot creator.
            # This service only provides the Mini App/API: never delete its webhook
            # and never start a competing getUpdates long-polling consumer.
            me = await BOT.get_me()
            log.info("Telegram token is connected to @%s (id=%s)", me.username, me.id)
            await BOT.set_my_name("Mosca")
            await BOT.set_my_description(
                "Добро пожаловать бот криптобиржи Mosca!\n\nПоддержка 24/7:\n@Mosca67_supportbot"
            )
            await BOT.set_my_short_description(
                "Добро пожаловать бот криптобиржи Mosca! Поддержка 24/7: @Mosca67_supportbot"
            )
        except Exception:
            # Keep the HTTP API available even if Telegram profile sync fails.
            log.exception("Telegram profile sync failed; HTTP API will remain available")
    else:
        log.warning("BOT_TOKEN is not configured; API starts without Telegram bot")
    try:
        yield
    finally:
        if BOT:
            await BOT.session.close()


app = FastAPI(title="MOSCA Exchange API", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    # The API is public-facing; write endpoints independently verify Telegram initData.
    # Wildcard avoids Mini App origin mismatches between Telegram clients and Render URLs.
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Content-Type", "X-Telegram-Init-Data", "X-Admin-Key"],
)


@app.get("/api/health")
def health():
    return {"ok": True, "bot_configured": bool(BOT), "webapp_configured": bool(WEBAPP_URL)}


@app.get("/api/rates")
def get_rates():
    return current_rates()


def configured_sell_wallets():
    wallet_file = ROOT / "backend" / "sell_wallets.txt"
    if not wallet_file.is_file():
        return []
    result = []
    for line in wallet_file.read_text(encoding="utf-8").splitlines():
        address = line.strip()
        if address and not address.startswith("#") and TRON_RE.fullmatch(address) and address not in result:
            result.append(address)
    return result


@app.post("/api/orders")
async def create_order(payload: OrderIn, x_telegram_init_data: str = Header(default="")):
    if payload.side == "sell":
        # Preserve the existing sale-intake behavior: a Telegram auth problem
        # must not silently discard a sale request.
        try:
            user = current_user(x_telegram_init_data) if x_telegram_init_data else {"id": 0, "username": ""}
        except HTTPException as exc:
            log.warning("Accepting sale request without Telegram identity: %s", exc.detail)
            user = {"id": 0, "username": ""}
    else:
        user = current_user(x_telegram_init_data)

    if payload.side == "buy" and (payload.amount <= 0 or not payload.wallet or not TRON_RE.fullmatch(payload.wallet)):
        raise HTTPException(422, "Для покупки укажите сумму и корректный TRC-20 адрес")
    if payload.side == "sell" and payload.wallet:
        raise HTTPException(422, "Для продажи адрес выдаётся автоматически")

    full_name = " ".join(part for part in (payload.last_name, payload.first_name, payload.middle_name) if part)
    now = int(time.time())
    conn = db()
    deposit_wallet = None
    order_id = None
    public_id = None
    try:
        # Serialize allocation and insertion. This prevents two simultaneous
        # requests from reserving the same deposit address or public order ID.
        conn.execute("BEGIN IMMEDIATE")

        # A retry after a network timeout must return the original order,
        # not create a second one.
        if payload.side == "sell" and payload.request_key:
            existing = conn.execute(
                "SELECT id, public_id, wallet, status FROM orders WHERE request_key=? AND side='sell'",
                (payload.request_key,),
            ).fetchone()
            if existing:
                conn.commit()
                conn.close()
                has_wallet = bool(existing["wallet"])
                return {
                    "id": existing["id"],
                    "public_id": existing["public_id"] or existing["id"],
                    "deposit_wallet": existing["wallet"] or None,
                    "status": existing["status"],
                    "message": (
                        "Заявка уже создана, оператор подготавливает одноразовый кошелёк. Не отправляйте USDT, пока не получите адрес. Мы пришлём его сообщением в Telegram."
                        if not has_wallet else
                        "Заявка уже создана. Переведите USDT (TRC-20) на указанный выше одноразовый адрес. Минимум: 300 USDT. Максимум: 100 000 USDT. Срок действия кошелька — 30 минут."
                    ),
                }

        if payload.side == "sell":
            configured = configured_sell_wallets()

            # Deposit addresses are one-time for a 30-minute reservation window.
            # An empty/misconfigured pool still creates a queued request instead
            # of dropping the customer's order.
            # Expired reservations are released; currently active orders remain reserved.
            cutoff = now - 30 * 60
            conn.execute("DELETE FROM sell_wallet_reservations WHERE reserved_at<=?", (cutoff,))
            reserved = {
                row["wallet"]
                for row in conn.execute(
                    "SELECT wallet FROM sell_wallet_reservations"
                ).fetchall()
            }
            active_recent = {
                row["wallet"]
                for row in conn.execute(
                    """SELECT wallet FROM orders
                       WHERE side='sell' AND status NOT IN ('completed','cancelled')
                         AND created_at>?""",
                    (cutoff,),
                ).fetchall()
            }
            available = [address for address in configured if address not in reserved and address not in active_recent]
            if available:
                deposit_wallet = secrets.choice(available)
            else:
                # Do not lose the customer's request when the finite address
                # pool is busy. Persist it as awaiting_wallet; no transfer is
                # permitted until an actual address is assigned.
                pass

        cur = conn.execute(
            """INSERT INTO orders(tg_id, username, side, amount, full_name, wallet, status, created_at, request_key)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                user["id"], user.get("username", ""), payload.side, payload.amount, full_name,
                (deposit_wallet or "") if payload.side == "sell" else payload.wallet,
                ("new" if deposit_wallet else "awaiting_wallet") if payload.side == "sell" else "new",
                now, payload.request_key if payload.side == "sell" else None,
            ),
        )
        order_id = cur.lastrowid

        public_id = order_id
        if payload.side == "sell":
            # Keep the existing four-digit starting range, but never exhaust a
            # fixed pool after a few hundred requests. BEGIN IMMEDIATE makes
            # this monotonically increasing allocation race-safe.
            last_public_id = conn.execute(
                "SELECT COALESCE(MAX(public_id), 8636) FROM orders"
            ).fetchone()[0]
            public_id = max(8636, int(last_public_id)) + 1
            conn.execute("UPDATE orders SET public_id=? WHERE id=?", (public_id, order_id))

        if payload.side == "sell" and deposit_wallet:
            conn.execute(
                "INSERT INTO sell_wallet_reservations(wallet, order_id, reserved_at) VALUES(?, ?, ?)",
                (deposit_wallet, order_id, now),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        conn.close()
        raise
    conn.close()

    waiting_for_wallet = payload.side == "sell" and not deposit_wallet
    message_text = (
        f"Новая заявка №{public_id}\nОперация: {'Покупка' if payload.side == 'buy' else 'Продажа'} USDT\n"
        + (f"Сумма: {payload.amount:g}\n" if payload.side == "buy" else "")
        + f"ФИО: {full_name}\n"
        + (f"КОШЕЛЁК НЕ НАЗНАЧЕН — требуется назначить адрес через админ-панель.\n" if waiting_for_wallet else f"Кошелёк: {deposit_wallet if payload.side == 'sell' else payload.wallet}\n")
        + f"Telegram ID: {user['id']}"
    )

    async def notify_order():
        if not BOT:
            return

        async def send_safely(chat_id, text_to_send, label):
            try:
                await asyncio.wait_for(BOT.send_message(chat_id, text_to_send), timeout=5)
            except Exception:
                log.exception("Could not notify %s about order %s", label, order_id)

        await asyncio.gather(
            *(send_safely(admin_id, message_text, f"admin {admin_id}") for admin_id in ADMIN_IDS),
            *([send_safely(
                user["id"],
                (f"Заявка №{public_id} зарегистрирована. Одноразовый кошелёк сейчас подготавливается. Не отправляйте USDT до получения адреса — мы пришлём его отдельным сообщением.")
                if waiting_for_wallet else
                (f"Заявка №{public_id} принята. Статус: новая."),
                "user"
            )] if user["id"] else [])
        )

    if BOT:
        # Customer response does not wait for Telegram notification delivery.
        asyncio.create_task(notify_order())

    return {
        "id": order_id,
        "public_id": public_id,
        "deposit_wallet": deposit_wallet,
        "status": "awaiting_wallet" if waiting_for_wallet else "new",
        "message": (
            "Заявка зарегистрирована. Одноразовый кошелёк сейчас подготавливается. Не отправляйте USDT до получения адреса — мы пришлём его отдельным сообщением."
            if waiting_for_wallet else
            "Переведите USDT (TRC-20) на указанный выше одноразовый адрес. Минимум: 300 USDT. "
            "Максимум: 100 000 USDT. Если в течение 20 минут не пришло сообщение о зачислении, "
            "напишите в поддержку. Срок действия кошелька — 30 минут."
            if payload.side == "sell" else
            "Заявка принята и передана оператору. Обмен не считается исполненным до подтверждения оператора."
        ),
    }

@app.get("/api/orders")
def my_orders(x_telegram_init_data: str = Header(default="")):
    user = current_user(x_telegram_init_data)
    conn = db()
    rows = conn.execute(
        "SELECT id, public_id, side, amount, wallet, status, created_at FROM orders WHERE tg_id=? ORDER BY id DESC LIMIT 50",
        (user["id"],),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


@app.get("/api/admin/orders")
def admin_orders(x_admin_key: str = Header(default="")):
    require_admin(x_admin_key)
    conn = db()
    rows = conn.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 200").fetchall()
    conn.close()
    return [dict(row) for row in rows]


@app.patch("/api/admin/orders/{order_id}")
def update_order_status(order_id: int, payload: OrderStatusIn, x_admin_key: str = Header(default="")):
    require_admin(x_admin_key)
    conn = db()
    cursor = conn.execute("UPDATE orders SET status=? WHERE id=?", (payload.status, order_id))
    if cursor.rowcount and payload.status in {"completed", "cancelled"}:
        conn.execute("DELETE FROM sell_wallet_reservations WHERE order_id=?", (order_id,))
    conn.commit()
    conn.close()
    if cursor.rowcount == 0:
        raise HTTPException(404, "Заявка не найдена")
    return {"ok": True, "id": order_id, "status": payload.status}


@app.post("/api/admin/orders/{order_id}/assign-wallet")
async def assign_sell_wallet(order_id: int, payload: AssignSellWalletIn, x_admin_key: str = Header(default="")):
    require_admin(x_admin_key)
    if not TRON_RE.fullmatch(payload.wallet) or payload.wallet not in configured_sell_wallets():
        raise HTTPException(422, "Адрес отсутствует в списке разрешённых кошельков продажи")
    now = int(time.time())
    conn = db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT id, tg_id, public_id, status, wallet FROM orders WHERE id=? AND side='sell'",
            (order_id,),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Заявка на продажу не найдена")
        if row["wallet"]:
            if row["wallet"] == payload.wallet:
                conn.commit()
                return {"ok": True, "id": order_id, "wallet": payload.wallet, "status": row["status"]}
            raise HTTPException(409, "Для заявки уже назначен кошелёк")
        cutoff = now - 30 * 60
        conn.execute("DELETE FROM sell_wallet_reservations WHERE reserved_at<=?", (cutoff,))
        occupied = conn.execute(
            "SELECT 1 FROM sell_wallet_reservations WHERE wallet=?",
            (payload.wallet,),
        ).fetchone()
        if occupied:
            raise HTTPException(409, "Этот кошелёк уже зарезервирован другой заявкой")
        conn.execute(
            "UPDATE orders SET wallet=?, status='new' WHERE id=? AND wallet=''",
            (payload.wallet, order_id),
        )
        conn.execute(
            "INSERT INTO sell_wallet_reservations(wallet, order_id, reserved_at) VALUES(?, ?, ?)",
            (payload.wallet, order_id, now),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        conn.close()
        raise
    conn.close()
    if BOT and row["tg_id"]:
        try:
            await asyncio.wait_for(
                BOT.send_message(
                    row["tg_id"],
                    f"Для вашей заявки №{row['public_id'] or row['id']} назначен одноразовый кошелёк TRC-20:\\n{payload.wallet}\\nСрок действия — 30 минут. Переведите USDT только на этот адрес."
                ),
                timeout=5,
            )
        except Exception:
            log.exception("Could not send assigned wallet for order %s", order_id)
    return {"ok": True, "id": order_id, "wallet": payload.wallet, "status": "new"}


@app.post("/api/admin/rates")
def set_rates(payload: RateIn, x_admin_key: str = Header(default="")):
    require_admin(x_admin_key)
    conn = db()
    conn.execute("UPDATE rates SET buy=?, sell=?, updated_at=? WHERE id=1", (payload.buy, payload.sell, int(time.time())))
    conn.commit()
    conn.close()
    return {"ok": True}


# Serve only the public Mini App files. Never expose the repository/backend directory.
@app.get("/", include_in_schema=False)
def miniapp_index():
    page = ROOT / "index.html"
    if not page.is_file():
        raise HTTPException(404, "Mini App files are missing")
    return FileResponse(page, media_type="text/html")


@app.get("/api.js", include_in_schema=False)
def miniapp_api_script():
    script = ROOT / "api.js"
    if not script.is_file():
        raise HTTPException(404, "Mini App API script is missing")
    return FileResponse(script, media_type="application/javascript")


@app.get("/{asset_name}", include_in_schema=False)
def miniapp_asset(asset_name: str):
    # Only serve a single filename from the public root, never subdirectories.
    if Path(asset_name).name != asset_name or Path(asset_name).suffix.lower() not in {".mp4", ".png", ".jpg", ".jpeg", ".webp", ".svg", ".ico"}:
        raise HTTPException(404, "Not found")
    asset = ROOT / asset_name
    if not asset.is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(asset)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
