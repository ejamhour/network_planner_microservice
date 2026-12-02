"""Start the development API independently of the VS Code lifecycle shell."""
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
LOG = Path('/tmp/cisei-network-api.log')
URL = 'http://127.0.0.1:8080/openapi.json'


def ready():
    try:
        with urllib.request.urlopen(URL, timeout=1) as response:
            return response.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


if ready():
    print(f'Networking API already responds at {URL}')
    sys.exit(0)

with LOG.open('a') as output:
    process = subprocess.Popen(
        [sys.executable, '-m', 'uvicorn', 'app.main_hub:hub_app',
         '--host', '0.0.0.0', '--port', '8080', '--reload'],
        cwd=ROOT, stdin=subprocess.DEVNULL, stdout=output,
        stderr=subprocess.STDOUT, start_new_session=True,
    )
for _ in range(30):
    if ready():
        print(f'Networking API ready at {URL}; log: {LOG}')
        sys.exit(0)
    if process.poll() is not None:
        break
    time.sleep(1)
print(f'Networking API failed to start; log: {LOG}', file=sys.stderr)
print(LOG.read_text(errors='replace')[-6000:], file=sys.stderr)
sys.exit(1)
