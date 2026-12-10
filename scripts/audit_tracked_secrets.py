"""Limited tracked-file secret scan; never emit matched contents."""
import ast,re,subprocess,sys
from pathlib import Path

def git(*args):
    return subprocess.check_output(["git",*args])
# Recover the previous literal from the base commit without printing or storing it.
base=sys.argv[1]
old=ast.parse(git("show",base+":routes/admin_auth.py").decode())
old_values=set()
for node in ast.walk(old):
    if isinstance(node,ast.Compare) and isinstance(node.left,ast.Name) and node.left.id=="password":
        for c in node.comparators:
            if isinstance(c,ast.Constant) and isinstance(c.value,str) and len(c.value)>=8:
                old_values.add(c.value.encode())
if not old_values:
    raise SystemExit("Could not identify old credential; scan requires review")
patterns={
 "private_key":re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
 "github_token":re.compile(rb"(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{50,})"),
 "google_api_key":re.compile(rb"AIza[0-9A-Za-z_-]{35}"),
 "supabase_secret":re.compile(rb"sb_secret_[A-Za-z0-9_-]{20,}"),
 "aws_access_key":re.compile(rb"AKIA[A-Z0-9]{16}"),
 "database_url_password":re.compile(rb"postgres(?:ql)?(?:\+\w+)?://[^:/\s]+:[^@\s]+@[^/\s]+"),
}
hits=[]
scanned=0
for raw in git("ls-files","-z").split(b"\0"):
    if not raw: continue
    path=Path(raw.decode("utf-8"))
    if path.is_symlink() or not path.is_file(): continue
    if path.stat().st_size>5*1024*1024: continue
    data=path.read_bytes()
    if b"\0" in data[:4096]: continue
    scanned+=1
    if any(secret in data for secret in old_values): hits.append((str(path),"retired_admin_credential"))
    for name,p in patterns.items():
        if p.search(data): hits.append((str(path),name))
print("Tracked text files scanned:",scanned)
for path,kind in hits: print("REVIEW",kind,path)
if any(kind=="retired_admin_credential" for _,kind in hits): raise SystemExit(1)
print("Known retired credential absent from scanned working tree; other matches require review.")
