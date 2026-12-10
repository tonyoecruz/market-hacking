"""RFC 6238 SHA1 TOTP, private PostgreSQL state, no credential logging."""
import base64
import hashlib
import hmac
import os
import re
import secrets
import struct
from datetime import timedelta
from sqlalchemy import text

IDLE=timedelta(minutes=20)
ABSOLUTE=timedelta(hours=2)
LOCK_SQL="SELECT *,clock_timestamp() AS server_now FROM scope3_market_internal.admin_auth_state WHERE singleton FOR UPDATE"

def configuration():
    raw=os.getenv("SCOPE3_ADMIN_PASSWORD_HASH","").strip()
    encoded=os.getenv("SCOPE3_ADMIN_TOTP_SECRET","").strip().upper()
    try:
        scheme,rounds,salt,digest=raw.split("$")
        if scheme!="pbkdf2_sha256" or rounds!="600000": return None
        salt,digest=bytes.fromhex(salt),bytes.fromhex(digest)
        if len(salt)!=16 or len(digest)!=32 or not re.fullmatch(r"[A-Z2-7]{32}",encoded): return None
        seed=base64.b32decode(encoded)
        if len(seed)!=20: return None
        fingerprint=hashlib.sha256(seed).hexdigest()
        version=hashlib.sha256(raw.encode()+b"\0"+seed).hexdigest()
        return salt,digest,seed,fingerprint,version
    except (ValueError,TypeError):
        return None

def password_ok(config,username,password):
    if not config or not isinstance(password,str) or len(password)>256: return False
    try: computed=hashlib.pbkdf2_hmac("sha256",password.encode(),config[0],600000)
    except UnicodeError: return False
    return hmac.compare_digest(computed,config[1]) and username=="admin"

def totp(seed,step,digits=6):
    digest=hmac.new(seed,struct.pack(">Q",step),hashlib.sha1).digest()
    offset=digest[-1]&15
    value=struct.unpack(">I",digest[offset:offset+4])[0]&0x7fffffff
    return str(value%10**digits).zfill(digits)

def matching_step(seed,code,unix_time):
    if not isinstance(code,str) or not re.fullmatch(r"[0-9]{6}",code): return None
    step=int(unix_time)//30
    matches=[n for n in (step-1,step,step+1) if n>=0 and hmac.compare_digest(totp(seed,n),code)]
    return max(matches) if matches else None

def token_digest(token):
    if not isinstance(token,str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}",token): return None
    return hashlib.sha256(token.encode()).hexdigest()

class AdminStore:
    def __init__(self,engine):
        if engine.dialect.name!="postgresql": raise RuntimeError("PostgreSQL required")
        self.engine=engine
    def reserve(self):
        with self.engine.begin() as c:
            r=c.execute(text(LOCK_SQL)).mappings().one()
            now=r["server_now"]
            attempts=[a for a in r["attempts"] if a>now-timedelta(seconds=60)]
            if len(attempts)>=5: return False
            attempts.append(now)
            c.execute(text("UPDATE scope3_market_internal.admin_auth_state SET attempts=:a WHERE singleton"),{"a":attempts})
            return True
    def issue(self,config,code):
        with self.engine.begin() as c:
            r=c.execute(text(LOCK_SQL)).mappings().one()
            now=r["server_now"]
            step=matching_step(config[2],code,now.timestamp())
            if step is None: return None
            if r["seed_fingerprint"]==config[3] and r["last_totp_step"] is not None and step<=r["last_totp_step"]: return None
            token=secrets.token_urlsafe(32)
            c.execute(text("""UPDATE scope3_market_internal.admin_auth_state SET seed_fingerprint=:f,last_totp_step=:s,
                session_digest=:d,credential_version=:v,created_at=:n,last_activity=:n WHERE singleton"""),
                {"f":config[3],"s":step,"d":token_digest(token),"v":config[4],"n":now})
            return token
    def session(self,config,token):
        digest=token_digest(token)
        if not config or not digest: return None
        with self.engine.begin() as c:
            r=c.execute(text(LOCK_SQL)).mappings().one()
            now=r["server_now"]
            if not r["session_digest"] or not hmac.compare_digest(r["session_digest"],digest): return None
            if r["credential_version"]!=config[4] or now-r["created_at"]>=ABSOLUTE or now-r["last_activity"]>=IDLE:
                c.execute(text("UPDATE scope3_market_internal.admin_auth_state SET session_digest=NULL WHERE singleton"))
                return None
            c.execute(text("UPDATE scope3_market_internal.admin_auth_state SET last_activity=:n WHERE singleton"),{"n":now})
            return {"username":"admin","role":"super_admin","mfa_verified":True}
    def revoke(self,token):
        digest=token_digest(token)
        if digest:
            with self.engine.begin() as c:
                c.execute(text("UPDATE scope3_market_internal.admin_auth_state SET session_digest=NULL WHERE singleton AND session_digest=:d"),{"d":digest})
