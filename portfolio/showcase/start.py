import hashlib
import os
import secrets
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
config = root / ".env.showcase"
if not config.exists():
    with config.open("x",encoding="ascii") as file:
        for key in ("OWNER_PASS","APP_PASS","REPORT_PASS","DEMO_PASSWORD","DEMO_SIGNING"):
            print(key + "=" + secrets.token_hex(32), file=file)
    config.chmod(0o600)

# Keep independent checkouts from sharing database volumes or overriding generated secrets.
project = "crm-showcase-" + hashlib.sha256(str(root).encode()).hexdigest()[:10]
for key in ("OWNER_PASS","APP_PASS","REPORT_PASS","DEMO_PASSWORD","DEMO_SIGNING"):
    os.environ.pop(key,None)
base = ["docker","compose","-p",project,"--env-file",str(config),"-f",str(root/"compose.yml")]
if sys.argv[1:] == ["stop"]:
    subprocess.run(base+["down"],check=True)
elif not sys.argv[1:]:
    subprocess.run(base+["build","setup"],check=True)
    subprocess.run(base+["up","-d","--wait","--wait-timeout","120"],check=True)
    print("Open /ui/ on", subprocess.check_output(base+["port","api","8000"],text=True).strip())
    print("Use manager@example.test or admin@example.test and DEMO_PASSWORD from",config)
else:
    raise SystemExit("Usage: python portfolio/showcase/start.py [stop]")
