import asyncio, hashlib, hmac, json, os, secrets, sqlite3, time\nfrom dotenv import load_dotenv\nload_dotenv()
from urllib.parse import parse_qsl
from contextlib import asynccontextmanager
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from aiogram import Bot, Dispatcher
from aiogram.filters import CommandStart
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo

DB=os.getenv("DATABASE_PATH","mosca.sqlite3")
BOT_TOKEN=os.getenv("BOT_TOKEN","")
WEBAPP_URL=os.getenv("WEBAPP_URL","")
SUPPORT_URL=os.getenv("SUPPORT_URL","https://t.me/Mosca67_Support")
ADMIN_IDS={int(x) for x in os.getenv("ADMIN_IDS","").split(",") if x.strip().isdigit()}
BOT=Bot(BOT_TOKEN) if BOT_TOKEN else None
DP=Dispatcher()

def db():
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY AUTOINCREMENT, tg_id INTEGER, username TEXT, side TEXT, amount REAL, full_name TEXT, wallet TEXT, status TEXT DEFAULT 'new', created_at INTEGER)""")
    c.execute("""CREATE TABLE IF NOT EXISTS rates(id INTEGER PRIMARY KEY CHECK(id=1), buy TEXT NOT NULL, sell TEXT NOT NULL, updated_at INTEGER NOT NULL)""")
    c.execute("INSERT OR IGNORE INTO rates VALUES(1,'—','—',?)",(int(time.time()),)); c.commit()
    return c

def validate_init_data(raw: str):
    if not BOT_TOKEN: raise HTTPException(503,"Bot is not configured")
    pairs=dict(parse_qsl(raw,keep_blank_values=True))
    received=pairs.pop("hash",None)
    if not received: raise HTTPException(401,"Missing Telegram signature")
    data_check="\n".join(f"{k}={v}" for k,v in sorted(pairs.items()))
    secret=hmac.new(b"WebAppData",BOT_TOKEN.encode(),hashlib.sha256).digest()
    expected=hmac.new(secret,data_check.encode(),hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected,received): raise HTTPException(401,"Invalid Telegram signature")
    auth_date=int(pairs.get("auth_date","0"))
    if abs(time.time()-auth_date)>86400: raise HTTPException(401,"Telegram session expired")
    try: return json.loads(pairs["user"])
    except Exception: raise HTTPException(401,"Invalid Telegram user")

def current_user(init_data):
    if not init_data: raise HTTPException(401,"Open this app inside Telegram")
    return validate_init_data(init_data)

class OrderIn(BaseModel):
    side:str
    amount:float=Field(gt=0,le=100000000)
    last_name:str=Field(min_length=1,max_length=80)
    first_name:str=Field(min_length=1,max_length=80)
    middle_name:str=Field(default="",max_length=80)
    wallet:str=Field(min_length=20,max_length=80)

class RateIn(BaseModel):
    buy:str
    sell:str

@DP.message(CommandStart())
async def start(m:Message):
    if not WEBAPP_URL:
        await m.answer("MOSCA: Mini App пока не настроен. Обратитесь в поддержку.")
        return
    kb=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Открыть MOSCA",web_app=WebAppInfo(url=WEBAPP_URL))],[InlineKeyboardButton(text="Поддержка",url=SUPPORT_URL)]])
    await m.answer("Добро пожаловать! Выберите действие:",reply_markup=kb)

@asynccontextmanager
async def lifespan(app):
    if BOT:
        task=asyncio.create_task(DP.start_polling(BOT))
    else: task=None
    yield
    if task:
        await DP.stop_polling(); task.cancel(); await BOT.session.close()

app=FastAPI(title="MOSCA Telegram Mini App API",lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=[x for x in [WEBAPP_URL] if x],allow_methods=["GET","POST"],allow_headers=["*"])

@app.get("/api/health")
def health(): return {"ok":True}

@app.get("/api/rates")
def rates():
    c=db(); r=c.execute("SELECT buy,sell,updated_at FROM rates WHERE id=1").fetchone(); c.close()
    return dict(r)

@app.post("/api/orders")
def create_order(payload:OrderIn, x_telegram_init_data:str=Header(default="")):
    user=current_user(x_telegram_init_data)
    if payload.side not in ("buy","sell"): raise HTTPException(422,"Invalid side")
    if not payload.wallet.startswith("T"): raise HTTPException(422,"Expected TRON wallet address")
    full_name=" ".join(x for x in [payload.last_name,payload.first_name,payload.middle_name] if x)
    c=db(); cur=c.execute("INSERT INTO orders(tg_id,username,side,amount,full_name,wallet,created_at) VALUES(?,?,?,?,?,?,?)",(user["id"],user.get("username",""),payload.side,payload.amount,full_name,payload.wallet,int(time.time())))
    oid=cur.lastrowid; c.commit(); c.close()
    if BOT:
        asyncio.create_task(BOT.send_message(user["id"],f"Заявка №{oid} принята и передана оператору. Статус: новая."))
    return {"id":oid,"status":"new","message":"Заявка принята и передана оператору. Обмен не считается исполненным до подтверждения оператора."}

@app.get("/api/orders")
def my_orders(x_telegram_init_data:str=Header(default="")):
    user=current_user(x_telegram_init_data); c=db()
    rows=c.execute("SELECT id,side,amount,status,created_at FROM orders WHERE tg_id=? ORDER BY id DESC LIMIT 50",(user["id"],)).fetchall(); c.close()
    return [dict(r) for r in rows]

@app.get("/api/admin/orders")
def admin_orders(x_admin_key:str=Header(default="")):
    if not os.getenv("ADMIN_KEY") or not secrets.compare_digest(x_admin_key,os.getenv("ADMIN_KEY","")): raise HTTPException(403,"Forbidden")
    c=db(); rows=c.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 200").fetchall(); c.close()
    return [dict(r) for r in rows]

@app.post("/api/admin/rates")
def set_rates(payload:RateIn,x_admin_key:str=Header(default="")):
    if not os.getenv("ADMIN_KEY") or not secrets.compare_digest(x_admin_key,os.getenv("ADMIN_KEY","")): raise HTTPException(403,"Forbidden")
    c=db(); c.execute("UPDATE rates SET buy=?,sell=?,updated_at=? WHERE id=1",(payload.buy,payload.sell,int(time.time()))); c.commit(); c.close()
    return {"ok":True}

if __name__=="__main__":
    import uvicorn
    uvicorn.run("app:app",host="0.0.0.0",port=int(os.getenv("PORT","8000")))
