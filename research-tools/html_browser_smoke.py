"""Exercise a rendered offline earnings report in headless Chrome.

This is deliberately required before an automated HTML replacement. A static
HTML or JavaScript syntax check cannot prove the charts actually draw.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


PROBE = """<script>
(() => {
  const first = document.getElementById('g1');
  const before = first?.querySelector('svg')?.getAttribute('data-y-max');
  const toggle = first?.querySelector('[data-legend] button:not(.show-all)');
  let legendWorks = false;
  if (toggle) {
    toggle.click();
    const changed = first.querySelector('svg')?.getAttribute('data-y-max');
    const restore = first.querySelector('[data-legend] button.show-all');
    restore?.click();
    legendWorks = Boolean(changed && first.querySelector('svg') && restore && before);
  }
  // A genuinely undisclosed cash-flow figure may leave its fixed chart empty.
  const required = ['g1', 'g2'];
  const rendered = required.filter(id => document.getElementById(id)?.querySelector('svg'));
  const result = {
    runtime: document.body.dataset.rendered,
    charts: document.querySelectorAll('.chart-card[data-rendered]').length,
    required: rendered,
    latestGroupBar: Boolean(first?.querySelector('svg rect')),
    legendWorks,
    viewport: window.innerWidth,
    documentWidth: document.documentElement.scrollWidth,
    diagnostics: window.reportDiagnostics || null
  };
  document.body.setAttribute('data-html-smoke', encodeURIComponent(JSON.stringify(result)));
})();
</script>"""


def chrome_path() -> str | None:
    explicit = os.environ.get("HTML_CHROME_PATH")
    if explicit and Path(explicit).is_file():
        return explicit
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    for candidate in (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                      r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"):
        if Path(candidate).is_file():
            return candidate
    return None


def check(path: Path) -> dict:
    executable = chrome_path()
    if not executable:
        return {"ok": False, "errors": ["headless Chrome is unavailable"]}
    original = path.read_text(encoding="utf-8")
    if "</body>" not in original:
        return {"ok": False, "errors": ["HTML body closing tag missing"]}
    with tempfile.TemporaryDirectory(prefix="earnings-html-smoke-") as temporary:
        probe = Path(temporary) / "probe.html"
        probe.write_text(original.replace("</body>", PROBE + "</body>", 1), encoding="utf-8")
        results = []
        errors = []
        for width, height in ((1280, 900), (390, 844)):
            profile = Path(temporary) / f"profile-{width}"
            command = [executable, "--headless=new", "--disable-gpu", "--no-sandbox",
                       "--disable-dev-shm-usage", "--no-first-run", "--allow-file-access-from-files",
                       f"--user-data-dir={profile}", f"--window-size={width},{height}",
                       "--virtual-time-budget=3000", "--dump-dom", probe.as_uri()]
            try:
                process = subprocess.run(command, capture_output=True, text=True,
                                         encoding="utf-8", errors="replace", timeout=35)
            except (OSError, subprocess.TimeoutExpired) as exc:
                errors.append(f"{width}px browser launch: {type(exc).__name__}")
                continue
            match = re.search(r'data-html-smoke="([^"]+)"', process.stdout)
            if process.returncode or not match:
                errors.append(f"{width}px browser did not complete probe")
                continue
            from urllib.parse import unquote
            result = json.loads(html.unescape(unquote(match.group(1))))
            results.append(result)
            if result.get("runtime") != "true" or not result.get("diagnostics", {}).get("ok"):
                errors.append(f"{width}px report runtime failed")
            if len(result.get("required", [])) != 2 or not result.get("latestGroupBar"):
                errors.append(f"{width}px required charts did not draw")
            if not result.get("legendWorks"):
                errors.append(f"{width}px legend toggle failed")
            if result.get("documentWidth", 99999) > result.get("viewport", 0) + 2:
                errors.append(f"{width}px horizontal page overflow")
        return {"ok": not errors, "errors": errors, "results": results}
