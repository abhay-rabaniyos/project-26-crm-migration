"""Capture P08.1 refined UI screenshots and run a small DOM smoke check.

Uses local Chrome over the DevTools protocol against the running dev servers.
Synthetic data only. Writes PNG files to docs/phase-evidence/P08.1/screenshots/.
"""
import asyncio
import base64
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import websockets

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
APP = "http://127.0.0.1:5173/"
PROJECT_ID = "20000000-0000-4000-8000-000000000001"
OUT = Path("docs/phase-evidence/P08.1/screenshots")
PORT = 9333


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self.next_id = 0

    async def send(self, method, params=None):
        self.next_id += 1
        current = self.next_id
        await self.ws.send(json.dumps({"id": current, "method": method, "params": params or {}}))
        while True:
            raw = await self.ws.recv()
            msg = json.loads(raw)
            if msg.get("id") == current:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    async def evaluate(self, expression):
        result = await self.send(
            "Runtime.evaluate",
            {"expression": expression, "awaitPromise": True, "returnByValue": True},
        )
        return result.get("result", {}).get("value")

    async def shot(self, name):
        data = await self.send("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
        OUT.mkdir(parents=True, exist_ok=True)
        path = OUT / name
        path.write_bytes(base64.b64decode(data["data"]))
        print("wrote", path)


async def wait_for(cdp, expression, timeout=20):
    start = time.time()
    while time.time() - start < timeout:
        if await cdp.evaluate(expression):
            return True
        await asyncio.sleep(0.3)
    return False


def click(cdp, selector):
    return cdp.evaluate(
        f"(() => {{ const el = document.querySelector({json.dumps(selector)});"
        f" if (!el) return false; el.click(); return true; }})()"
    )


def set_select(cdp, selector, value):
    return cdp.evaluate(
        f"""(() => {{
          const el = document.querySelector({json.dumps(selector)});
          if (!el) return false;
          const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
          setter.call(el, {json.dumps(value)});
          el.dispatchEvent(new Event('change', {{ bubbles: true }}));
          return true;
        }})()"""
    )


async def main():
    profile = tempfile.mkdtemp(prefix="p081-refine-")
    chrome = subprocess.Popen(
        [
            CHROME,
            "--headless=new",
            f"--remote-debugging-port={PORT}",
            f"--user-data-dir={profile}",
            "--window-size=1440,1100",
            "--no-first-run",
            "--no-default-browser-check",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(40):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=1)
                break
            except Exception:
                time.sleep(0.3)
        targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json"))
        page = next(t for t in targets if t["type"] == "page")
        async with websockets.connect(page["webSocketDebuggerUrl"], max_size=20 * 1024 * 1024) as ws:
            cdp = CDP(ws)
            await cdp.send("Page.enable")
            await cdp.send("Runtime.enable")
            await cdp.send("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 1100, "deviceScaleFactor": 1, "mobile": False})
            await cdp.send("Page.navigate", {"url": APP})
            await wait_for(cdp, "document.querySelector('[data-testid=\"identity-select\"]') !== null")
            await wait_for(cdp, f"document.querySelector('[data-testid=\"project-option-{PROJECT_ID}\"]') !== null")
            await click(cdp, f"[data-testid=\"project-option-{PROJECT_ID}\"]")
            await wait_for(cdp, "document.querySelector('[data-testid=\"overview-package-readiness\"]') !== null")
            await asyncio.sleep(1.5)
            print("analyst overview title:", await cdp.evaluate("document.querySelector('[data-testid=\"next-action-card\"] h2')?.textContent"))
            print("pathway steps:", await cdp.evaluate("document.querySelectorAll('[data-testid^=\"pathway-\"]').length"))
            print("overview package status:", await cdp.evaluate("document.querySelector('[data-testid=\"overview-package-status\"]')?.textContent?.trim()"))
            await cdp.shot("after_refinement_analyst_overview.png")

            for tab, name in [
                ("connections", "after_refinement_analyst_connections.png"),
                ("discovery", "after_refinement_analyst_discovery.png"),
                ("dependencies", "after_refinement_analyst_relationships.png"),
                ("quality", "after_refinement_analyst_quality.png"),
                ("simulation", "after_refinement_analyst_simulation.png"),
            ]:
                await click(cdp, f"[data-testid=\"tab-{tab}\"]")
                await asyncio.sleep(1.3)
                await cdp.shot(name)

            # Analyst at 390 px: no horizontal page overflow.
            await cdp.send("Emulation.setDeviceMetricsOverride", {"width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": True})
            await click(cdp, "[data-testid=\"tab-overview\"]")
            await asyncio.sleep(1.0)
            widths = await cdp.evaluate("({scroll: document.documentElement.scrollWidth, inner: window.innerWidth})")
            print("analyst 390px widths:", widths)
            await cdp.shot("after_refinement_analyst_overview_390.png")
            await cdp.send("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 1100, "deviceScaleFactor": 1, "mobile": False})

            # Reviewer: split-pane review desk.
            await set_select(cdp, "[data-testid=\"identity-select\"]", "dev.reviewer.alpha")
            await wait_for(cdp, f"document.querySelector('[data-testid=\"project-option-{PROJECT_ID}\"]') !== null")
            await asyncio.sleep(1.0)
            await click(cdp, f"[data-testid=\"project-option-{PROJECT_ID}\"]")
            await wait_for(cdp, "document.querySelector('[data-testid=\"overview-package-readiness\"]') !== null")
            await asyncio.sleep(1.5)
            print("reviewer overview title:", await cdp.evaluate("document.querySelector('[data-testid=\"next-action-card\"] h2')?.textContent"))
            await cdp.shot("after_refinement_reviewer_overview.png")
            await click(cdp, "[data-testid=\"tab-simulation\"]")
            await wait_for(cdp, "document.querySelector('[data-testid=\"review-queue\"]') !== null")
            await asyncio.sleep(1.8)
            print("review queue items:", await cdp.evaluate("document.querySelectorAll('.rd-queue-item').length"))
            print("decision cards:", await cdp.evaluate("document.querySelectorAll('.rd-decision').length"))
            await cdp.shot("after_refinement_reviewer_review_desk.png")

            errors = await cdp.evaluate("window.__p081Errors ? window.__p081Errors.length : 0")
            print("captured errors marker:", errors)
    finally:
        chrome.terminate()
        try:
            chrome.wait(timeout=5)
        except Exception:
            chrome.kill()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print("CAPTURE_FAILED:", exc)
        sys.exit(1)
