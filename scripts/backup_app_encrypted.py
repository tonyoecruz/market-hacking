"""Owner-operated app-schema backup only, not full Supabase DR.
Run from a trusted workstation outside any synced/Git directory. Configure
libpq service scope3-backup with official host, user, database, CA and pgpass.
Never run this against production from GitHub Actions.
"""
import argparse
import hashlib
from pathlib import Path
import subprocess
from datetime import datetime,timezone
import json
import os

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination",type=Path,help="Existing private encrypted local volume")
    args=parser.parse_args()
    parent=args.destination.resolve(strict=True)
    if not parent.is_dir() or any((p/".git").exists() for p in (parent,*parent.parents)):
        raise SystemExit("Use a private local destination outside Git")
    directory=parent/("scope3-app-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    directory.mkdir(mode=0o700)
    partial=directory/"app.dump.gpg.partial"
    target=directory/"app.dump.gpg"
    digest=hashlib.sha256()
    processes=[]
    env=dict(os.environ)
    # Require a local password file; never accept a secret in CLI arguments.
    env.pop("PGPASSWORD",None)
    try:
        dump=subprocess.Popen(["pg_dump","--no-password","--dbname=service=scope3-backup sslmode=verify-full gssencmode=disable","--format=custom","--schema=public","--schema=scope3_market_internal"],stdout=subprocess.PIPE,env=env)
        processes.append(dump)
        encrypt=subprocess.Popen(["gpg","--no-symkey-cache","--symmetric","--cipher-algo","AES256","--output",str(partial)],stdin=subprocess.PIPE)
        processes.append(encrypt)
        while True:
            data=dump.stdout.read(1024*1024)
            if not data:break
            digest.update(data)
            encrypt.stdin.write(data)
        dump.stdout.close()
        encrypt.stdin.close()
        if dump.wait()!=0 or encrypt.wait()!=0:raise RuntimeError("Backup or encryption failed")
        decrypted=subprocess.Popen(["gpg","--no-symkey-cache","--decrypt",str(partial)],stdout=subprocess.PIPE)
        processes.append(decrypted)
        verify=hashlib.sha256()
        for data in iter(lambda:decrypted.stdout.read(1024*1024),b""):verify.update(data)
        decrypted.stdout.close()
        if decrypted.wait()!=0 or verify.digest()!=digest.digest():raise RuntimeError("Backup verification failed")
        partial.rename(target)
        (directory/"manifest.json").write_text(json.dumps({"scope":"APP_SCHEMAS_ONLY","created_utc":datetime.now(timezone.utc).isoformat(),"plaintext_sha256":digest.hexdigest(),"encrypted_bytes":target.stat().st_size,"restore_verified":False},indent=2),encoding="utf-8")
        print("Encrypted app-schema backup verified byte-for-byte; isolated restore still required.")
        print("No roles, managed Auth, Storage objects or external secrets included.")
    except BaseException:
        for proc in processes:
            if proc.poll() is None:proc.kill()
            proc.wait()
        partial.unlink(missing_ok=True)
        raise SystemExit("Backup incomplete; do not use for release authorization") from None

if __name__=="__main__":main()
