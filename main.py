8import os, json, sqlite3, uuid, secrets, hashlib, hmac, base64, time
from datetime import datetime, timezone
from pathlib import Path
import requests
from fastapi import FastAPI, HTTPException, Header, UploadFile, File, Form, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

BASE = Path(__file__).resolve().parent
DB = Path(os.getenv('DB_PATH', str(BASE / 'acid_store.db')))
FILES = Path(os.getenv('PRIVATE_FILES_DIR', str(BASE / 'private_files')))
FILES.mkdir(parents=True, exist_ok=True)
ADMIN_TOKEN = os.getenv('ADMIN_TOKEN', '')
MPESA_ENV = os.getenv('MPESA_ENV', 'sandbox').lower()
MPESA_BASE = 'https://api.safaricom.co.ke' if MPESA_ENV == 'production' else 'https://sandbox.safaricom.co.ke'
PRODUCTS = {
 'ACID FX PRO MTF': ('ACID_FX_PRO_MTF.ex5', 'PRICE_ACID_FX_PRO_MTF'),
 'TITAN FX': ('TITAN_FX.ex5', 'PRICE_TITAN_FX'),
 'NT 47 SNIPER': ('NT_47_SNIPER.ex5', 'PRICE_NT_47_SNIPER'),
 'SCALPER254': ('SCALPER254.ex5', 'PRICE_SCALPER254'),
}
app = FastAPI(title='ACID BOT STORE API', version='1.0.0')
app.add_middleware(CORSMiddleware, allow_origins=os.getenv('CORS_ORIGINS','*').split(','), allow_credentials=False, allow_methods=['GET','POST'], allow_headers=['*'])

class OrderIn(BaseModel):
    product: str
    name: str = Field(min_length=2, max_length=100)
    phone: str = Field(min_length=10, max_length=15)
    mt5Account: str = Field(min_length=3, max_length=30)
    broker: str = Field(min_length=2, max_length=100)
    notes: str = Field(default='', max_length=500)

class LicenseIn(BaseModel):
    license_id: str
    mt5_account: str


def db():
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row
    c.execute('''CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, product TEXT, name TEXT, phone TEXT, mt5_account TEXT, broker TEXT, notes TEXT, amount INTEGER, status TEXT, checkout_id TEXT, merchant_id TEXT, receipt TEXT, license_id TEXT, created_at TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS releases(product TEXT PRIMARY KEY, filename TEXT, version TEXT, updated_at TEXT)''')
    c.commit(); return c

def admin(auth):
    if not ADMIN_TOKEN or not auth or not hmac.compare_digest(auth, 'Bearer '+ADMIN_TOKEN):
        raise HTTPException(401, 'Admin authentication required')

def price_for(product):
    _, key=PRODUCTS[product]
    raw=os.getenv(key,'')
    if not raw.isdigit() or int(raw)<=0: raise HTTPException(503, f'Price for {product} is not configured yet')
    return int(raw)

def phone_ke(v):
    n=''.join(ch for ch in v if ch.isdigit())
    if n.startswith('0') and len(n)==10: n='254'+n[1:]
    if n.startswith('7') or n.startswith('1'): n='254'+n
    if not (n.startswith('254') and len(n)==12): raise HTTPException(400,'Enter a valid Kenyan M-Pesa number, e.g. 07XXXXXXXX')
    return n

def daraja_token():
    key=os.getenv('MPESA_CONSUMER_KEY',''); secret=os.getenv('MPESA_CONSUMER_SECRET','')
    if not key or not secret: raise HTTPException(503,'M-Pesa credentials are not configured')
    r=requests.get(MPESA_BASE+'/oauth/v1/generate?grant_type=client_credentials',auth=(key,secret),timeout=20); r.raise_for_status(); return r.json()['access_token']

def stk_push(order_id, amount, phone):
    shortcode=os.getenv('MPESA_SHORTCODE',''); passkey=os.getenv('MPESA_PASSKEY',''); callback=os.getenv('MPESA_CALLBACK_URL','')
    if not all([shortcode,passkey,callback,os.getenv('MPESA_CONSUMER_KEY'),os.getenv('MPESA_CONSUMER_SECRET')]):
        raise HTTPException(503,'M-Pesa Daraja is not fully configured. No payment has been taken.')
    timestamp=datetime.now().strftime('%Y%m%d%H%M%S')
    password=base64.b64encode((shortcode+passkey+timestamp).encode()).decode()
    payload={'BusinessShortCode':shortcode,'Password':password,'Timestamp':timestamp,'TransactionType':os.getenv('MPESA_TRANSACTION_TYPE','CustomerPayBillOnline'),'Amount':amount,'PartyA':phone,'PartyB':shortcode,'PhoneNumber':phone,'CallBackURL':callback,'AccountReference':order_id[:12],'TransactionDesc':'ACID BOT STORE purchase'}
    r=requests.post(MPESA_BASE+'/mpesa/stkpush/v1/processrequest',headers={'Authorization':'Bearer '+daraja_token()},json=payload,timeout=30); r.raise_for_status(); data=r.json()
    if data.get('ResponseCode')!='0': raise HTTPException(502, data.get('ResponseDescription','M-Pesa request failed'))
    return data

@app.on_event('startup')
def startup():
    c=db(); c.close()

@app.get('/api/health')
def health(): return {'service':'ACID BOT STORE API','status':'online','payments':'configured' if os.getenv('MPESA_CONSUMER_KEY') and os.getenv('MPESA_CALLBACK_URL') else 'not_configured'}

@app.get('/api/catalogue')
def catalogue():
    c=db(); rows={r['product']:r for r in c.execute('SELECT * FROM releases')}; c.close()
    result=[]
    for p in PRODUCTS:
        _, key=PRODUCTS[p]; raw=os.getenv(key,'')
        result.append({'product':p,'price_kes':int(raw) if raw.isdigit() and int(raw)>0 else None,'download_ready':p in rows,'version':rows[p]['version'] if p in rows else None})
    return {'products':result,'delivery':'EX5 only','licence':'one MT5 account per purchase'}

@app.post('/api/orders')
def create_order(order: OrderIn):
    if order.product not in PRODUCTS: raise HTTPException(400,'Unknown product')
    amount=price_for(order.product); phone=phone_ke(order.phone); oid=str(uuid.uuid4())
    c=db(); c.execute('INSERT INTO orders VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(oid,order.product,order.name,phone,order.mt5Account,order.broker,order.notes,amount,'payment_pending',None,None,None,None,datetime.now(timezone.utc).isoformat())); c.commit(); c.close()
    try: result=stk_push(oid,amount,phone)
    except Exception:
        c=db(); c.execute("UPDATE orders SET status='payment_setup_error' WHERE id=?",(oid,)); c.commit(); c.close(); raise
    c=db(); c.execute('UPDATE orders SET checkout_id=?,merchant_id=? WHERE id=?',(result.get('CheckoutRequestID'),result.get('MerchantRequestID'),oid)); c.commit(); c.close()
    return {'order_id':oid,'status':'payment_pending','amount_kes':amount,'customer_message':result.get('CustomerMessage','Check your phone and complete the M-Pesa prompt.')}

@app.post('/api/mpesa/callback')
async def mpesa_callback(request: Request):
    body=await request.json(); stk=body.get('Body',{}).get('stkCallback',{}); checkout=stk.get('CheckoutRequestID'); code=stk.get('ResultCode')
    if not checkout: return {'ResultCode':0,'ResultDesc':'Accepted'}
    c=db(); row=c.execute('SELECT * FROM orders WHERE checkout_id=?',(checkout,)).fetchone()
    if row and code==0:
        meta=stk.get('CallbackMetadata',{}).get('Item',[]); vals={x.get('Name'):x.get('Value') for x in meta}
        # Only the provider callback can mark an order paid. Account is bound once at successful payment.
        license_id='ACID-'+secrets.token_hex(12).upper()
        c.execute("UPDATE orders SET status='paid',receipt=?,license_id=? WHERE id=?",(str(vals.get('MpesaReceiptNumber','')),license_id,row['id']))
    elif row:
        c.execute("UPDATE orders SET status='payment_failed' WHERE id=?",(row['id'],))
    c.commit(); c.close(); return {'ResultCode':0,'ResultDesc':'Accepted'}

@app.get('/api/orders/{order_id}')
def order_status(order_id:str):
    c=db(); r=c.execute('SELECT id,product,amount,status,license_id,receipt FROM orders WHERE id=?',(order_id,)).fetchone(); c.close()
    if not r: raise HTTPException(404,'Order not found')
    return dict(r)

@app.post('/api/license/verify')
def verify_license(data: LicenseIn):
    c=db(); r=c.execute('SELECT product,mt5_account,status FROM orders WHERE license_id=?',(data.license_id,)).fetchone(); c.close()
    if not r or r['status']!='paid' or not hmac.compare_digest(str(r['mt5_account']),str(data.mt5_account)):
        return {'valid':False,'message':'Licence invalid or MT5 account does not match'}
    return {'valid':True,'product':r['product'],'message':'Account licence verified'}

@app.post('/admin/releases/{product}')
async def upload_release(product:str, version:str=Form(...), file:UploadFile=File(...), authorization:str|None=Header(default=None)):
    admin(authorization)
    if product not in PRODUCTS: raise HTTPException(404,'Unknown product')
    expected=PRODUCTS[product][0]
    if not file.filename.lower().endswith('.ex5'): raise HTTPException(400,'Only compiled EX5 files are accepted')
    data=await file.read()
    if not data or len(data)>25*1024*1024: raise HTTPException(400,'File is empty or exceeds 25 MB')
    safe=hashlib.sha256(data).hexdigest()[:16]+'_'+expected
    (FILES/safe).write_bytes(data)
    c=db(); c.execute('INSERT OR REPLACE INTO releases VALUES(?,?,?,?)',(product,safe,version,datetime.now(timezone.utc).isoformat())); c.commit(); c.close()
    return {'published':True,'product':product,'version':version,'filename':expected,'sha256':hashlib.sha256(data).hexdigest()}

@app.get('/api/download/{order_id}')
def download(order_id:str, license_id:str, mt5_account:str):
    c=db(); order=c.execute('SELECT * FROM orders WHERE id=?',(order_id,)).fetchone()
    if not order or order['status']!='paid' or not order['license_id'] or not hmac.compare_digest(order['license_id'],license_id) or not hmac.compare_digest(order['mt5_account'],mt5_account):
        c.close(); raise HTTPException(403,'Paid order and matching MT5 licence required')
    release=c.execute('SELECT * FROM releases WHERE product=?',(order['product'],)).fetchone(); c.close()
    if not release: raise HTTPException(404,'Compiled EX5 release is not published yet')
    path=FILES/release['filename']
    if not path.exists(): raise HTTPException(404,'Release file unavailable')
    return FileResponse(path,filename=PRODUCTS[order['product']][0],media_type='application/octet-stream')

@app.get('/')
def root():
    p=BASE.parent/'frontend'/'index.html'
    return HTMLResponse(p.read_text())
