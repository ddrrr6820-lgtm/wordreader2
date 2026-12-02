"""Build WordReader Pages from the stable wordreader.zip upload."""
from pathlib import Path, PurePosixPath
import hashlib, json, re, shutil, stat, zipfile

src = Path('wordreader.zip')
out = Path('_site')
version = 'pages-' + hashlib.sha256(src.read_bytes() + Path(__file__).read_bytes()).hexdigest()[:20]
if out.exists():
    shutil.rmtree(out)
out.mkdir()
with zipfile.ZipFile(src) as z:
    for info in z.infolist():
        p = PurePosixPath(info.filename)
        if p.is_absolute() or '..' in p.parts or '\\' in info.filename or stat.S_ISLNK(info.external_attr >> 16):
            raise ValueError(f'Unsafe archive member: {info.filename}')
    z.extractall(out)
for name in ('index.html', 'sw.js', 'offline.js', 'offline-files.json'):
    if not (out / name).is_file():
        raise ValueError(f'Missing {name}; ZIP must contain the app at its root')
files = json.loads((out / 'offline-files.json').read_text())
for f in files:
    p = PurePosixPath(f)
    if p.is_absolute() or '..' in p.parts or (f != './' and not (out / f).is_file()):
        raise ValueError(f'Invalid or missing offline resource: {f}')

def replace_once(s, pattern, replacement):
    s, n = re.subn(pattern, replacement, s, count=1)
    if n != 1:
        raise ValueError(f'Unsupported WordReader structure: {pattern}')
    return s

sw = out / 'sw.js'
s = sw.read_text()
s = replace_once(s, r"\bVERSION='[^']+'", f"VERSION='{version}'")
s = replace_once(s, r'\bFILES=\[[^\n]*?\];', 'FILES=' + json.dumps(files) + ';')
# Wait to activate until the reader is back at the library, or all old tabs close.
s = replace_once(s, r'await self\.skipWaiting\(\);', '')
s += "\nself.addEventListener('message', e => { if (e.data === 'WR_ACTIVATE') e.waitUntil(self.skipWaiting()); });\n"
sw.write_text(s)

offline = out / 'offline.js'
s = offline.read_text()
s = replace_once(s, r"\bversion='[^']+'", f"version='{version}'")
# Keep the original cache diagnostics and controllerchange reload handler.
s += r'''
;(() => {
  if (!navigator.serviceWorker) return;
  let registration, checking = false, lastCheck = 0;
  const atLibrary = () => document.getElementById('reading')?.hidden === true &&
    !document.getElementById('backupExport')?.disabled;
  function activateWhenSafe() {
    if (document.visibilityState === 'visible' && atLibrary() && registration?.waiting)
      registration.waiting.postMessage('WR_ACTIVATE');
  }
  async function poll() {
    if (checking || document.visibilityState !== 'visible' || !atLibrary() || !navigator.onLine) return;
    activateWhenSafe();
    if (Date.now() - lastCheck < 30000) return;
    checking = true; lastCheck = Date.now();
    try {
      registration = await navigator.serviceWorker.register('./sw.js', {updateViaCache:'none'});
      registration.addEventListener('updatefound', () => {
        const worker = registration.installing;
        worker?.addEventListener('statechange', () => {
          if (worker.state === 'installed') activateWhenSafe();
        });
      }, {once:true});
      await registration.update();
      activateWhenSafe();
    } catch (error) { console.debug('WordReader update check:', error); }
    finally { checking = false; }
  }
  document.addEventListener('visibilitychange', poll);
  window.addEventListener('online', poll);
  const reader = document.getElementById('reading');
  if (reader) new MutationObserver(() => { activateWhenSafe(); poll(); }).observe(reader, {attributes:true, attributeFilter:['hidden']});
  setInterval(poll, 180000);
  // Retry activation if a download/backup was in progress.
  setInterval(activateWhenSafe, 5000);
  poll();
})();
'''
offline.write_text(s)
(out / '.nojekyll').touch()
(out / 'version.json').write_text(json.dumps({'version': version}) + '\n')
print(f'Built {version}: {len(files)} offline resources validated')
