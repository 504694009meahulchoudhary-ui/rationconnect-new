"""Ration Connect product API backed by PostgreSQL and JWT sessions."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
import argparse, hashlib, json, math, os, secrets, smtplib, ssl, threading, time, uuid, re, getpass
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from urllib.parse import quote
import jwt
import psycopg
from psycopg.rows import dict_row
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, InvalidHashError

ROOT = Path(__file__).parent.resolve()
DATABASE_URL = os.environ.get('DATABASE_URL', '')
JWT_SECRET_KEY = os.environ.get('JWT_SECRET_KEY', '')
JWT_ISSUER = 'ration-connect'
JWT_AUDIENCE = 'ration-connect-web'
JWT_LIFETIME = int(os.environ.get('JWT_ACCESS_TOKEN_MINUTES', '480'))
COOKIE_SECURE = os.environ.get('COOKIE_SECURE', 'false').lower() == 'true'
LOCK = threading.RLock()
ROLES = {"beneficiary":"Asha Devi", "dealer":"Ramesh Kumar", "warehouse":"Meera Rao", "transporter":"Imran Khan", "admin":"Network administrator", "grievance":"Grievance officer"}
ROLE_SET = set(ROLES)
PASSWORDS = PasswordHasher()
LOGIN_ATTEMPTS = {}
RECOVERY_ATTEMPTS = {}

def load_env_file():
    env_file=ROOT/'.env'
    if env_file.exists():
        for line in env_file.read_text(encoding='utf-8').splitlines():
            line=line.strip()
            if line and not line.startswith('#') and '=' in line:
                key,value=line.split('=',1); os.environ.setdefault(key.strip(),value.strip().strip('"').strip("'"))

def smtp_is_configured():
    return all(os.environ.get(k) for k in ('SMTP_HOST','SMTP_FROM'))

def send_password_reset_email(email,reset_url):
    host=os.environ['SMTP_HOST']; port=int(os.environ.get('SMTP_PORT','587'))
    message=EmailMessage()
    message['Subject']='Reset your Ration Connect password'
    message['From']=os.environ['SMTP_FROM']; message['To']=email
    message.set_content(f"We received a request to reset your Ration Connect password.\n\nOpen this one-time link within 30 minutes:\n{reset_url}\n\nIf you did not request this, you can ignore this email.")
    use_ssl=os.environ.get('SMTP_USE_SSL','false').lower()=='true'
    client_class=smtplib.SMTP_SSL if use_ssl else smtplib.SMTP
    with client_class(host,port,timeout=12) as client:
        if not use_ssl:
            client.ehlo(); client.starttls(context=ssl.create_default_context()); client.ehlo()
        username=os.environ.get('SMTP_USERNAME',''); password=os.environ.get('SMTP_PASSWORD','')
        if username: client.login(username,password)
        client.send_message(message)

class PGConnection:
    """Keep the existing compact SQL API while using PostgreSQL placeholders."""
    def __init__(self, raw): self.raw = raw
    def execute(self, sql, params=()): return self.raw.execute(sql.replace('?', '%s'), params)
    def executescript(self, sql):
        for statement in sql.split(';'):
            if statement.strip(): self.raw.execute(statement)

@contextmanager
def connect():
    if not DATABASE_URL: raise RuntimeError('DATABASE_URL is required. Copy .env.example to .env and configure PostgreSQL.')
    with psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=5) as raw:
        yield PGConnection(raw)

def init_db():
    with connect() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users (id UUID PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL, password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('beneficiary','dealer','warehouse','transporter','admin','grievance')), active BOOLEAN NOT NULL DEFAULT TRUE, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
        CREATE TABLE IF NOT EXISTS auth_sessions (id UUID PRIMARY KEY, user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE, expires_at TIMESTAMPTZ NOT NULL, revoked BOOLEAN NOT NULL DEFAULT FALSE, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
        CREATE INDEX IF NOT EXISTS idx_auth_sessions_user ON auth_sessions(user_id, expires_at);
        CREATE TABLE IF NOT EXISTS password_reset_tokens (id UUID PRIMARY KEY, user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE, token_hash TEXT UNIQUE NOT NULL, expires_at TIMESTAMPTZ NOT NULL, used_at TIMESTAMPTZ, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
        CREATE INDEX IF NOT EXISTS idx_password_reset_user ON password_reset_tokens(user_id, expires_at);
        CREATE TABLE IF NOT EXISTS inventory (commodity TEXT PRIMARY KEY, opening DOUBLE PRECISION NOT NULL, received DOUBLE PRECISION NOT NULL DEFAULT 0, distributed DOUBLE PRECISION NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS warehouse_inventory (commodity TEXT PRIMARY KEY, quantity DOUBLE PRECISION NOT NULL CHECK(quantity>=0));
        CREATE TABLE IF NOT EXISTS consignments (id TEXT PRIMARY KEY, source TEXT, destination TEXT, commodity TEXT, dispatched DOUBLE PRECISION, received DOUBLE PRECISION DEFAULT 0, stage TEXT, delay INTEGER DEFAULT 0, updated TEXT);
        CREATE TABLE IF NOT EXISTS events (id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, consignment_id TEXT, stage TEXT, note TEXT, actor TEXT, at TEXT);
        CREATE TABLE IF NOT EXISTS grievances (id TEXT PRIMARY KEY, category TEXT, description TEXT, shop TEXT DEFAULT 'Kuvempunagar FPS 018', status TEXT, created TEXT, resolution TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS transactions (id TEXT PRIMARY KEY, commodity TEXT, quantity DOUBLE PRECISION, beneficiary TEXT, created TEXT, request_key TEXT);
        """)
        c.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_transactions_request_key ON transactions(request_key)')
        if not c.execute("SELECT 1 FROM consignments WHERE id='RC-1024'").fetchone():
            seed(c)
        else:
            if not c.execute('SELECT 1 FROM inventory LIMIT 1').fetchone():
                c.execute("INSERT INTO inventory VALUES ('Rice', 240, 0, 0)"); c.execute("INSERT INTO inventory VALUES ('Wheat', 180, 0, 0)")
            if not c.execute('SELECT 1 FROM warehouse_inventory LIMIT 1').fetchone():
                c.execute("INSERT INTO warehouse_inventory VALUES ('Rice',1000)"); c.execute("INSERT INTO warehouse_inventory VALUES ('Wheat',700)")
    
def stamp(): return time.strftime('%Y-%m-%d %H:%M:%S')
def rowdict(r): return dict(r) if r else None
def seed(c):
    now=stamp(); c.execute("INSERT INTO inventory VALUES ('Rice', 240, 0, 0)"); c.execute("INSERT INTO inventory VALUES ('Wheat', 180, 0, 0)")
    c.execute("INSERT INTO warehouse_inventory VALUES ('Rice',1000)"); c.execute("INSERT INTO warehouse_inventory VALUES ('Wheat',700)")
    c.execute("INSERT INTO consignments(id,source,destination,commodity,dispatched,stage,updated) VALUES ('RC-1024','Mysuru Central Warehouse','Kuvempunagar FPS 018','Rice',500,'IN_TRANSIT',?)",(now,))
    c.execute("INSERT INTO events(consignment_id,stage,note,actor,at) VALUES ('RC-1024','DISPATCHED','500 kg sealed and dispatched from warehouse','Meera Rao',?)",(now,))
    c.execute("INSERT INTO events(consignment_id,stage,note,actor,at) VALUES ('RC-1024','IN_TRANSIT','Vehicle accepted the delivery','Imran Khan',?)",(now,))
def snapshot():
    with connect() as c:
        inv=[dict(r) | {"remaining":round(r['opening']+r['received']-r['distributed'],2)} for r in c.execute("SELECT * FROM inventory")]
        warehouse=[dict(r) for r in c.execute("SELECT * FROM warehouse_inventory")]
        cons=[dict(r) for r in c.execute("SELECT * FROM consignments ORDER BY updated DESC")]
        grievances=[dict(r) for r in c.execute("SELECT * FROM grievances ORDER BY created DESC")]
        tx=[dict(r) for r in c.execute("SELECT * FROM transactions ORDER BY created DESC")]
        ev=[dict(r) for r in c.execute("SELECT * FROM events ORDER BY id DESC LIMIT 12")]
        return {"inventory":inv,"warehouseInventory":warehouse,"consignments":cons,"grievances":grievances,"transactions":tx,"events":ev,"metrics":{"consignments":len(cons),"inTransit":sum(x['stage'] in ('DISPATCHED','IN_TRANSIT','DELAYED') for x in cons),"discrepancies":sum(x['stage']=='DISCREPANCY' for x in cons),"complaints":sum(x['status'] not in ('RESOLVED','CLOSED') for x in grievances),"available":sum(x['stage']=='AVAILABLE' for x in cons)}}

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*a,**kw): super().__init__(*a,directory=str(ROOT/'static'),**kw)
    def log_message(self,*a): pass
    def send_json(self,code,obj,headers=None):
        body=json.dumps(obj).encode(); self.send_response(code); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Content-Length',str(len(body))); self.send_header('Cache-Control','no-store')
        for k,v in (headers or {}).items(): self.send_header(k,v)
        self.end_headers(); self.wfile.write(body)
    def body(self):
        try:
            length=int(self.headers.get('Content-Length','0') or 0)
            if length>16384:
                self.send_json(413,{'error':'Request is too large.'}); return None
            value=json.loads(self.rfile.read(length) or b'{}')
            return value if isinstance(value,dict) else {}
        except Exception: return {}
    def current_user(self):
        cookies={part.strip().split('=',1)[0]:part.strip().split('=',1)[1] for part in self.headers.get('Cookie','').split(';') if '=' in part}
        token=cookies.get('rc_access','')
        if not token or not JWT_SECRET_KEY: return None
        try:
            claims=jwt.decode(token,JWT_SECRET_KEY,algorithms=['HS256'],issuer=JWT_ISSUER,audience=JWT_AUDIENCE,options={'require':['exp','iat','iss','aud','sub','jti']})
            with connect() as c:
                row=c.execute('SELECT u.id,u.email,u.name,u.role,u.active,s.revoked FROM auth_sessions s JOIN users u ON u.id=s.user_id WHERE s.id=? AND s.user_id=? AND s.expires_at>NOW()', (uuid.UUID(claims['jti']),uuid.UUID(claims['sub']))).fetchone()
            return dict(row) if row and row['active'] and not row['revoked'] else None
        except (jwt.InvalidTokenError, psycopg.Error, RuntimeError, ValueError): return None
    def role(self):
        user=self.current_user()
        return user['role'] if user else None
    def require(self,*roles):
        user=self.current_user()
        if not user: self.send_json(401,{"error":"Sign in to continue."}); return None
        if roles and user['role'] not in roles: self.send_json(403,{"error":"Your account is not authorised for this action."}); return None
        return user['role']
    def do_GET(self):
        path=urlparse(self.path).path
        if path=='/api/state':
            role=self.require()
            if not role: return
            data=snapshot()
            if role not in ('beneficiary','dealer','admin','grievance'): data['grievances']=[]
            if role not in ('beneficiary','dealer','admin'): data['transactions']=[]
            if role=='beneficiary': data['events']=[]
            self.send_json(200,data); return
        if path=='/api/public/status':
            with connect() as c: item=rowdict(c.execute("SELECT id,commodity,dispatched,received,destination,stage,delay,updated FROM consignments WHERE id='RC-1024'").fetchone())
            self.send_json(200,{"consignment":item,"demo":True}); return
        if path.startswith('/api/public/consignments/'):
            cid=path.rsplit('/',1)[-1].upper()
            with connect() as c:
                item=rowdict(c.execute('SELECT id,commodity,dispatched,received,destination,stage,delay,updated FROM consignments WHERE id=?',(cid,)).fetchone())
                events=[dict(r) for r in c.execute('SELECT stage,note,at FROM events WHERE consignment_id=? ORDER BY id',(cid,))] if item else []
            if not item:self.send_json(404,{"error":"We could not find that sample consignment."});return
            self.send_json(200,{"consignment":item,"events":events,"demo":True});return
        if path.startswith('/api/public/grievances/'):
            gid=path.rsplit('/',1)[-1].upper()
            if not (len(gid)==10 and gid.startswith('RCG-')): self.send_json(404,{"error":"We could not find that grievance reference."});return
            with connect() as c: item=rowdict(c.execute('SELECT id,category,shop,status,created,resolution FROM grievances WHERE id=?',(gid,)).fetchone())
            if not item:self.send_json(404,{"error":"We could not find that grievance reference."});return
            self.send_json(200,{"grievance":item,"sample":True});return
        if path=='/api/session':
            user=self.current_user(); self.send_json(200,{'authenticated':bool(user),'role':user['role'] if user else None,'name':user['name'] if user else '', 'email':user['email'] if user else ''}); return
        if path=='/api/health':
            try:
                with connect() as c: c.execute('SELECT 1')
                self.send_json(200,{"ok":True,"database":"postgresql","mode":"fictional product preview"})
            except Exception: self.send_json(503,{"ok":False,"database":"unavailable"})
            return
        if path.startswith('/api/'): self.send_json(404,{"error":"Not found"}); return
        if path=='/' or not Path(path.lstrip('/')).suffix: self.path='/index.html'
        return super().do_GET()
    def do_POST(self):
        path=urlparse(self.path).path; data=self.body()
        if data is None:return
        if path in ('/api/auth/login','/api/auth/register','/api/auth/logout','/api/auth/forgot-password','/api/auth/reset-password') and self.headers.get('Origin'):
            if urlparse(self.headers['Origin']).netloc != self.headers.get('Host'):
                self.send_json(403,{'error':'Request origin is not allowed.'}); return
        if path=='/api/auth/login':
            email=str(data.get('email','')).strip().lower()[:254]; password=str(data.get('password',''))
            ip=self.client_address[0]; now=time.time(); attempts=[t for t in LOGIN_ATTEMPTS.get(ip,[]) if now-t<60]
            if len(attempts)>=10: self.send_json(429,{'error':'Too many sign-in attempts. Try again in a minute.'}); return
            attempts.append(now); LOGIN_ATTEMPTS[ip]=attempts
            if len(password)>1024 or not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',email): self.send_json(401,{'error':'Email or password is incorrect.'}); return
            with connect() as c: user=c.execute('SELECT id,email,name,password_hash,role,active FROM users WHERE email=?',(email,)).fetchone()
            try: valid=bool(user and user['active'] and PASSWORDS.verify(user['password_hash'],password))
            except Exception: valid=False
            if not valid: self.send_json(401,{'error':'Email or password is incorrect.'}); return
            LOGIN_ATTEMPTS.pop(ip,None)
            now=datetime.now(timezone.utc); expires=now+timedelta(minutes=JWT_LIFETIME); sid=uuid.uuid4()
            with connect() as c: c.execute('INSERT INTO auth_sessions(id,user_id,expires_at) VALUES (?,?,?)',(sid,user['id'],expires))
            token=jwt.encode({'sub':str(user['id']),'jti':str(sid),'iat':now,'exp':expires,'iss':JWT_ISSUER,'aud':JWT_AUDIENCE},JWT_SECRET_KEY,algorithm='HS256')
            cookie=f"rc_access={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={JWT_LIFETIME*60}"+('; Secure' if COOKIE_SECURE else '')
            self.send_json(200,{'ok':True,'role':user['role'],'name':user['name'],'email':user['email']},{'Set-Cookie':cookie}); return
        if path=='/api/auth/register':
            email=str(data.get('email','')).strip().lower()[:254]; name=str(data.get('name','')).strip()[:120]; password=str(data.get('password','')); confirmation=str(data.get('confirm_password',''))
            if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',email) or len(name)<2:
                self.send_json(400,{'error':'Enter your name and a valid email address.'}); return
            if password!=confirmation:
                self.send_json(400,{'error':'The passwords do not match.'}); return
            if len(password)<12 or len(password.encode('utf-8'))>1024:
                self.send_json(400,{'error':'Use a password between 12 and 1024 bytes.'}); return
            uid=uuid.uuid4()
            try:
                with connect() as c: c.execute("INSERT INTO users(id,email,name,password_hash,role) VALUES (?,?,?,?,'beneficiary')",(uid,email,name,PASSWORDS.hash(password)))
            except psycopg.errors.UniqueViolation: self.send_json(409,{'error':'An account with that email already exists.'}); return
            self.send_json(201,{'ok':True,'message':'Account created. Sign in to continue.'}); return
        if path=='/api/auth/forgot-password':
            app_env=os.environ.get('APP_ENV','production').lower()
            expose_local_link=app_env=='development' and os.environ.get('EXPOSE_RESET_LINK','false').lower()=='true'
            if app_env=='production' and not smtp_is_configured():
                self.send_json(503,{'error':'Password recovery is not configured yet. Please contact the service administrator.'}); return
            ip=self.client_address[0]; now=time.time(); attempts=[t for t in RECOVERY_ATTEMPTS.get(ip,[]) if now-t<900]
            if len(attempts)>=6: self.send_json(429,{'error':'Too many recovery requests. Please try again in 15 minutes.'}); return
            attempts.append(now); RECOVERY_ATTEMPTS[ip]=attempts
            email=str(data.get('email','')).strip().lower()[:254]
            generic={'ok':True,'message':'If an active account exists for that email, recovery instructions will arrive shortly. If nothing arrives, contact the service administrator.'}
            if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',email): self.send_json(200,generic); return
            with connect() as c: user=c.execute('SELECT id FROM users WHERE email=? AND active=TRUE',(email,)).fetchone()
            if not user: self.send_json(200,generic); return
            raw_token=secrets.token_urlsafe(32); token_hash=hashlib.sha256(raw_token.encode()).hexdigest(); reset_id=uuid.uuid4()
            with connect() as c:
                c.execute('UPDATE password_reset_tokens SET used_at=NOW() WHERE user_id=? AND used_at IS NULL',(user['id'],))
                c.execute('INSERT INTO password_reset_tokens(id,user_id,token_hash,expires_at) VALUES (?,?,?,NOW()+INTERVAL \'30 minutes\')',(reset_id,user['id'],token_hash))
            base_url=os.environ.get('APP_BASE_URL','http://127.0.0.1:8000').rstrip('/')
            reset_url=f"{base_url}/reset-password?token={quote(raw_token,safe='')}"
            if smtp_is_configured():
                try: send_password_reset_email(email,reset_url)
                except Exception as exc:
                    with connect() as c: c.execute('UPDATE password_reset_tokens SET used_at=NOW() WHERE id=?',(reset_id,))
                    print(f'Password reset email failed for configured SMTP service: {type(exc).__name__}')
                    self.send_json(200,generic); return
            elif expose_local_link: generic['reset_url']=reset_url
            else:
                with connect() as c: c.execute('UPDATE password_reset_tokens SET used_at=NOW() WHERE id=?',(reset_id,))
                self.send_json(503,{'error':'Password recovery is not configured yet. Please contact the service administrator.'}); return
            self.send_json(200,generic); return
        if path=='/api/auth/reset-password':
            token=str(data.get('token','')); password=str(data.get('password','')); confirmation=str(data.get('confirm_password',''))
            if len(password)<12 or len(password.encode('utf-8'))>1024 or password!=confirmation:
                self.send_json(400,{'error':'Passwords must match and contain at least 12 characters.'}); return
            token_hash=hashlib.sha256(token.encode()).hexdigest()
            with connect() as c:
                row=c.execute('UPDATE password_reset_tokens SET used_at=NOW() WHERE token_hash=? AND used_at IS NULL AND expires_at>NOW() RETURNING user_id',(token_hash,)).fetchone()
                if not row: self.send_json(400,{'error':'This reset link is invalid or expired. Request a new link.'}); return
                c.execute('UPDATE users SET password_hash=? WHERE id=?',(PASSWORDS.hash(password),row['user_id']))
                c.execute('UPDATE auth_sessions SET revoked=TRUE WHERE user_id=?',(row['user_id'],))
                c.execute('UPDATE password_reset_tokens SET used_at=NOW() WHERE user_id=? AND used_at IS NULL',(row['user_id'],))
            self.send_json(200,{'ok':True,'message':'Password updated. Sign in with your new password.'}); return
        if path=='/api/auth/logout':
            user=self.current_user()
            if user:
                cookies={part.strip().split('=',1)[0]:part.strip().split('=',1)[1] for part in self.headers.get('Cookie','').split(';') if '=' in part}
                try:
                    claims=jwt.decode(cookies.get('rc_access',''),JWT_SECRET_KEY,algorithms=['HS256'],issuer=JWT_ISSUER,audience=JWT_AUDIENCE)
                    with connect() as c: c.execute('UPDATE auth_sessions SET revoked=TRUE WHERE id=?',(uuid.UUID(claims['jti']),))
                except jwt.InvalidTokenError: pass
            suffix='; Secure' if COOKIE_SECURE else ''
            self.send_json(200,{'ok':True},{'Set-Cookie':f'rc_access=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0{suffix}'}); return
        if path=='/api/demo/reset':
            if not self.require('admin'): return
            with LOCK:
                with connect() as c:
                    c.execute('DELETE FROM events'); c.execute('DELETE FROM transactions'); c.execute('DELETE FROM grievances'); c.execute('DELETE FROM consignments'); c.execute('DELETE FROM inventory'); c.execute('DELETE FROM warehouse_inventory'); seed(c)
            self.send_json(200,{"ok":True,"state":snapshot()}); return
        if path=='/api/warehouse/dispatch':
            role=self.require('warehouse')
            if not role:return
            commodity=str(data.get('commodity',''))[:40]; destination=str(data.get('destination','')).strip()[:120]
            try: qty=float(data.get('quantity'))
            except (TypeError,ValueError):self.send_json(400,{"error":"Enter a valid dispatch quantity."});return
            if not math.isfinite(qty) or qty<=0:self.send_json(400,{"error":"Dispatch quantity must be a finite number greater than zero."});return
            if not destination:self.send_json(400,{"error":"Enter a destination shop."});return
            with LOCK,connect() as c:
                stock=c.execute('SELECT quantity FROM warehouse_inventory WHERE commodity=?',(commodity,)).fetchone()
                if not stock or qty>stock['quantity']:self.send_json(409,{"error":"That quantity exceeds warehouse stock."});return
                cid='RC-'+secrets.token_hex(3).upper(); now=stamp(); c.execute('UPDATE warehouse_inventory SET quantity=quantity-? WHERE commodity=?',(qty,commodity)); c.execute("INSERT INTO consignments(id,source,destination,commodity,dispatched,stage,updated) VALUES (?,?,?,?,?,'DISPATCHED',?)",(cid,'Mysuru Central Warehouse',destination,commodity,qty,now))
                c.execute("INSERT INTO events(consignment_id,stage,note,actor,at) VALUES (?,?,?,?,?)",(cid,'ALLOCATED',f'{qty:g} kg allocated to {destination}',ROLES[role],now)); c.execute("INSERT INTO events(consignment_id,stage,note,actor,at) VALUES (?,?,?,?,?)",(cid,'DISPATCHED',f'{qty:g} kg dispatched from warehouse',ROLES[role],now))
            self.send_json(201,{"ok":True,"id":cid,"state":snapshot()});return
        if path=='/api/consignments/checkpoint':
            role=self.require('transporter');
            if not role:return
            cid=str(data.get('id','')); stage=data.get('stage'); allowed={'IN_TRANSIT','DELAYED','ARRIVED'}
            if stage not in allowed:self.send_json(400,{"error":"Choose a valid checkpoint."});return
            with LOCK,connect() as c:
                item=c.execute('SELECT * FROM consignments WHERE id=?',(cid,)).fetchone()
                if not item or item['stage'] in ('VERIFIED','AVAILABLE','CANCELLED'):self.send_json(409,{"error":"This consignment cannot accept another checkpoint."});return
                if stage=='IN_TRANSIT' and item['stage'] not in ('DISPATCHED','IN_TRANSIT'):self.send_json(409,{"error":"A delivery cannot move back to in-transit after arrival."});return
                if stage=='ARRIVED' and item['stage'] not in ('DISPATCHED','IN_TRANSIT','ARRIVED'):self.send_json(409,{"error":"This delivery cannot move to arrived from its current stage."});return
                if stage=='DELAYED': c.execute("UPDATE consignments SET delay=1,updated=? WHERE id=?",(stamp(),cid)); underlying=item['stage']
                else: c.execute("UPDATE consignments SET stage=?,updated=? WHERE id=?",(stage,stamp(),cid)); underlying=stage
                note=str(data.get('note') or ('Delay reported; delivery stage remains '+underlying if stage=='DELAYED' else 'Checkpoint recorded: '+stage))[:240]
                c.execute("INSERT INTO events(consignment_id,stage,note,actor,at) VALUES (?,?,?,?,?)",(cid,stage,note,ROLES[role],stamp()))
            self.send_json(200,{"ok":True,"state":snapshot()});return
        if path=='/api/consignments/verify':
            role=self.require('dealer');
            if not role:return
            cid=str(data.get('id','')); qty=data.get('received')
            try: qty=float(qty)
            except (TypeError,ValueError): self.send_json(400,{"error":"Enter a received quantity."});return
            if not math.isfinite(qty):self.send_json(400,{"error":"Quantity must be a finite number."});return
            with LOCK,connect() as c:
                item=c.execute('SELECT * FROM consignments WHERE id=?',(cid,)).fetchone()
                if not item or item['stage'] not in ('IN_TRANSIT','DELAYED','ARRIVED'):self.send_json(409,{"error":"This delivery is not ready for verification."});return
                if qty<0 or qty>item['dispatched']:self.send_json(400,{"error":"Quantity must be between 0 and the dispatched amount."});return
                stage='AVAILABLE' if qty==item['dispatched'] else 'DISCREPANCY'
                c.execute('UPDATE consignments SET received=?,stage=?,updated=? WHERE id=?',(qty,stage,stamp(),cid))
                if stage=='AVAILABLE':c.execute('UPDATE inventory SET received=received+? WHERE commodity=?',(qty,item['commodity']))
                c.execute("INSERT INTO events(consignment_id,stage,note,actor,at) VALUES (?,?,?,?,?)",(cid,stage,f"Received {qty:g} kg against {item['dispatched']:g} kg dispatched"+("; discrepancy flagged for review" if stage=='DISCREPANCY' else "; stock is now available"),ROLES[role],stamp()))
            self.send_json(200,{"ok":True,"stage":stage,"notification":stage=='AVAILABLE',"state":snapshot()});return
        if path=='/api/transactions':
            role=self.require('dealer');
            if not role:return
            commodity=data.get('commodity'); beneficiary=str(data.get('beneficiary','Asha Devi'))[:100]
            try: qty=float(data.get('quantity'))
            except (TypeError,ValueError): self.send_json(400,{"error":"Enter a valid quantity."});return
            if not math.isfinite(qty) or qty<=0:self.send_json(400,{"error":"Quantity must be a finite number greater than zero."});return
            request_key=str(data.get('request_key',''))[:100]
            if not request_key:self.send_json(400,{"error":"A transaction request key is required."});return
            with LOCK,connect() as c:
                previous=c.execute('SELECT * FROM transactions WHERE request_key=?',(request_key,)).fetchone()
                if previous:
                    receipt=dict(previous) | {"shop":"Kuvempunagar FPS 018","demo":True}
                    self.send_json(200,{"ok":True,"duplicate":True,"receipt":receipt,"state":snapshot()});return
                stock=c.execute('SELECT opening+received-distributed AS available FROM inventory WHERE commodity=?',(commodity,)).fetchone()
                if not stock or qty>stock['available']:self.send_json(409,{"error":"That quantity exceeds available stock."});return
                limits={"Rice":15.0,"Wheat":10.0}
                limit=limits.get(commodity)
                if limit is None:self.send_json(400,{"error":"Choose a supported demonstration commodity."});return
                collected=c.execute('SELECT COALESCE(SUM(quantity),0) AS total FROM transactions WHERE beneficiary=? AND commodity=?',(beneficiary,commodity)).fetchone()['total']
                if collected+qty>limit:self.send_json(409,{"error":f"That exceeds the illustrative {limit:g} kg monthly {commodity.lower()} entitlement for this sample household."});return
                tid='TX-'+secrets.token_hex(3).upper(); created=stamp(); c.execute('UPDATE inventory SET distributed=distributed+? WHERE commodity=?',(qty,commodity)); c.execute('INSERT INTO transactions(id,commodity,quantity,beneficiary,created,request_key) VALUES (?,?,?,?,?,?)',(tid,commodity,qty,beneficiary,created,request_key))
            self.send_json(201,{"ok":True,"receipt":{"id":tid,"commodity":commodity,"quantity":qty,"beneficiary":beneficiary,"created":created,"shop":"Kuvempunagar FPS 018","demo":True},"state":snapshot()});return
        if path=='/api/grievances':
            role=self.require('beneficiary');
            if not role:return
            category=str(data.get('category','Other'))[:60]; description=str(data.get('description','')).strip()[:1000]; shop=str(data.get('shop','Kuvempunagar FPS 018')).strip()[:120]
            categories={'Ration not received','Partial quantity','Dealer refused distribution','Authentication issue','Shop closed','Incorrect entitlement','Other'}
            if category not in categories:self.send_json(400,{"error":"Choose a listed grievance category."});return
            if len(description)<5:self.send_json(400,{"error":"Please add a little more detail."});return
            gid='RCG-'+secrets.token_hex(3).upper()
            with connect() as c:c.execute('INSERT INTO grievances(id,category,description,shop,status,created) VALUES (?,?,?,?,?,?)',(gid,category,description,shop,'SUBMITTED',stamp()))
            self.send_json(201,{"ok":True,"id":gid,"state":snapshot()});return
        if path=='/api/grievances/update':
            role=self.require('grievance');
            if not role:return
            gid=str(data.get('id','')); status=data.get('status'); note=str(data.get('resolution',''))[:600]
            if status not in ('UNDER_REVIEW','ACTION_REQUIRED','RESOLVED','CLOSED'):self.send_json(400,{"error":"Choose a valid grievance status."});return
            with connect() as c:
                item=c.execute('SELECT status FROM grievances WHERE id=?',(gid,)).fetchone()
                if not item:self.send_json(404,{"error":"Grievance not found."});return
                allowed={'SUBMITTED':{'UNDER_REVIEW','ACTION_REQUIRED','RESOLVED'},'UNDER_REVIEW':{'ACTION_REQUIRED','RESOLVED'},'ACTION_REQUIRED':{'UNDER_REVIEW','RESOLVED'},'RESOLVED':{'CLOSED'},'CLOSED':set()}
                if status not in allowed[item['status']]:self.send_json(409,{"error":f"Cannot move a {item['status']} grievance to {status}."});return
                c.execute('UPDATE grievances SET status=?,resolution=? WHERE id=?',(status,note,gid))
            self.send_json(200,{"ok":True,"state":snapshot()});return
        self.send_json(404,{"error":"Not found"})

def create_user(role,email,name):
    if role not in ROLE_SET: raise SystemExit('Invalid role.')
    email=email.strip().lower()
    if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',email): raise SystemExit('Enter a valid email address.')
    password=getpass.getpass('New account password (12+ characters): ')
    if len(password)<12: raise SystemExit('Password must contain at least 12 characters.')
    confirm=getpass.getpass('Confirm password: ')
    if password!=confirm: raise SystemExit('Passwords did not match.')
    try:
        with connect() as c: c.execute('INSERT INTO users(id,email,name,password_hash,role) VALUES (?,?,?,?,?)',(uuid.uuid4(),email,name.strip(),PASSWORDS.hash(password),role))
    except psycopg.errors.UniqueViolation: raise SystemExit('That email already has an account.')
    print(f'Created {role} account for {email}.')

def set_password(email):
    email=email.strip().lower()
    with connect() as c: user=c.execute('SELECT id FROM users WHERE email=?',(email,)).fetchone()
    if not user: raise SystemExit('No account has that email address.')
    password=getpass.getpass('New account password (12+ characters): ')
    if len(password)<12: raise SystemExit('Password must contain at least 12 characters.')
    confirm=getpass.getpass('Confirm password: ')
    if password!=confirm: raise SystemExit('Passwords did not match.')
    with connect() as c:
        c.execute('UPDATE users SET password_hash=? WHERE id=?',(PASSWORDS.hash(password),user['id']))
        c.execute('UPDATE auth_sessions SET revoked=TRUE WHERE user_id=?',(user['id'],))
    print(f'Password updated and active sessions revoked for {email}.')

if __name__=='__main__':
    load_env_file()
    DATABASE_URL=os.environ.get('DATABASE_URL',''); JWT_SECRET_KEY=os.environ.get('JWT_SECRET_KEY','')
    COOKIE_SECURE=os.environ.get('COOKIE_SECURE','false').lower()=='true'; JWT_LIFETIME=int(os.environ.get('JWT_ACCESS_TOKEN_MINUTES','480'))
    if len(JWT_SECRET_KEY.encode())<32: raise SystemExit('Set JWT_SECRET_KEY to a random value of at least 32 characters in .env.')
    parser=argparse.ArgumentParser(); sub=parser.add_subparsers(dest='command')
    user_parser=sub.add_parser('create-user',help='Provision an account with an authorised role'); user_parser.add_argument('--role',choices=sorted(ROLE_SET),required=True); user_parser.add_argument('--email',required=True); user_parser.add_argument('--name',required=True)
    password_parser=sub.add_parser('set-password',help='Change a password and revoke active sessions'); password_parser.add_argument('--email',required=True)
    args=parser.parse_args(); init_db()
    if args.command=='create-user': create_user(args.role,args.email,args.name)
    elif args.command=='set-password': set_password(args.email)
    else:
        port=int(os.environ.get('PORT','8000')); print(f"Ration Connect: http://127.0.0.1:{port}"); ThreadingHTTPServer((os.environ.get('HOST','127.0.0.1'),port),Handler).serve_forever()
