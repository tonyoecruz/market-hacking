"""Run locally, not on CI or Render. Paste only the resulting hash in Render."""
import getpass,hashlib,secrets

p=getpass.getpass("Nova senha administrativa (mínimo 20 caracteres): ")
q=getpass.getpass("Confirme a nova senha: ")
if p!=q or len(p)<20 or len(p)>256:
    raise SystemExit("Senhas não conferem ou tamanho inválido.")
salt=secrets.token_bytes(16)
digest=hashlib.pbkdf2_hmac("sha256",p.encode(),salt,600000)
print("SCOPE3_ADMIN_PASSWORD_HASH (cole somente o valor abaixo no Render):")
print("pbkdf2_sha256$600000$"+salt.hex()+"$"+digest.hex())
