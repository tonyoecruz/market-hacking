"""Run locally in a private terminal. No network or file writes."""
import base64,getpass,hashlib,secrets
p=getpass.getpass("Nova senha (20 a 256 caracteres): ")
q=getpass.getpass("Confirme a senha: ")
if p!=q or not 20<=len(p)<=256: raise SystemExit("Senha inválida")
salt=secrets.token_bytes(16)
digest=hashlib.pbkdf2_hmac("sha256",p.encode(),salt,600000)
seed=base64.b32encode(secrets.token_bytes(20)).decode()
print("SCOPE3_ADMIN_PASSWORD_HASH=pbkdf2_sha256$600000$"+salt.hex()+"$"+digest.hex())
print("SCOPE3_ADMIN_TOTP_SECRET="+seed)
print("Cadastre a chave no autenticador: SCOPE3 admin, TOTP, SHA1, 6 dígitos, 30 segundos.")
print("Guarde a chave de recuperação em local seguro. Não cole em chat/Git.")
