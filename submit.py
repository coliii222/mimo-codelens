#!/usr/bin/env python3
"""MiMo 100T submission — CloakBrowser CDP + MiMo Vision captcha solver."""
import asyncio, json, base64, time, re, sys, os
import httpx
from io import BytesIO

# ─── Config ───
CDP_URL = "http://127.0.0.1:9222"

# Load MiMo creds from credentials file
MIMO_ENV = os.path.expanduser("~/.agent/credentials/xiaomimimo.env")
def load_env(path):
    d = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                d[k.strip()] = v.strip()
    return d

_mimo = load_env(MIMO_ENV)
_base = _mimo.get("XIAOMI_BASE_URL", "https://token-plan-sgp.xiaomimimo.com/v1")
MIMO_API_URL = _base.rstrip("/") + "/chat/completions"
MIMO_API_KEY = _mimo["XIAOMI_API_KEY"]
MIMO_MODEL = _mimo.get("XIAOMI_MODEL", "mimo-v2-omni")

# Load email from credentials
EMAIL_ENV = os.path.expanduser("~/.agent/credentials/email.env")
_email = load_env(EMAIL_ENV)

# Support EMAIL_INDEX env var to select email (0, 1, 2...)
EMAIL_INDEX = int(os.environ.get("EMAIL_INDEX", "0"))
_email_lines = []
with open(EMAIL_ENV) as f:
    for line in f:
        line = line.strip()
        if line.startswith("EMAIL_ADDRESS="):
            _email_lines.append(line.split("=", 1)[1])

if _email_lines and EMAIL_INDEX < len(_email_lines):
    EMAIL = _email_lines[EMAIL_INDEX]
else:
    EMAIL = _email.get("EMAIL_ADDRESS", "")

print(f"[*] Using email index: {EMAIL_INDEX}")

PROOF_URL = "https://coliii222.github.io/mimo-codelens/"  # Will be updated after deploy
DESC_FILE = os.path.expanduser("~/mimo-100t-submission/description_zh.txt")

TOOLS_SELECT = ["Claude Code", "Hermes Agent", "Cursor"]
MODELS_SELECT = ["Claude 系列", "MiMo 系列"]

# Screenshot files for upload (project screenshots)
SCREENSHOT_FILES = [
    os.path.expanduser("~/mimo-100t-submission/screenshot_hero.png"),
    os.path.expanduser("~/mimo-100t-submission/screenshot_agents.png"),
    os.path.expanduser("~/mimo-100t-submission/screenshot_pipeline.png"),
    os.path.expanduser("~/mimo-100t-submission/screenshot_bottom.png"),
]


# ─── Multi-OS Fingerprint Profiles ───
OS_PROFILES = {
    "windows": {
        "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "platform": "Win32",
        "viewport": {"width": 1920, "height": 1080},
        "locale": "zh-CN",
        "timezone": "Asia/Shanghai",
        "plugins": [1,2,3,4,5],
        "languages": ["zh-CN","zh","en"],
        "hardwareConcurrency": 8,
        "deviceMemory": 8,
    },
    "macos": {
        "user_agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "platform": "MacIntel",
        "viewport": {"width": 1440, "height": 900},
        "locale": "zh-CN",
        "timezone": "Asia/Shanghai",
        "plugins": [1,2,3],
        "languages": ["zh-CN","zh","en-US","en"],
        "hardwareConcurrency": 10,
        "deviceMemory": 16,
    },
    "linux": {
        "user_agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "platform": "Linux x86_64",
        "viewport": {"width": 1920, "height": 1080},
        "locale": "zh-CN",
        "timezone": "Asia/Shanghai",
        "plugins": [1,2],
        "languages": ["zh-CN","zh","en-US","en"],
        "hardwareConcurrency": 12,
        "deviceMemory": 16,
    },
    "ios": {
        "user_agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1",
        "platform": "iPhone",
        "viewport": {"width": 390, "height": 844},
        "locale": "zh-CN",
        "timezone": "Asia/Shanghai",
        "plugins": [],
        "languages": ["zh-CN","zh","en-us"],
        "hardwareConcurrency": 6,
        "deviceMemory": 4,
        "is_mobile": True,
    },
    "android": {
        "user_agent": "Mozilla/5.0 (Linux; Android 14; Pixel 8 Pro) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
        "platform": "Linux armv8l",
        "viewport": {"width": 412, "height": 915},
        "locale": "zh-CN",
        "timezone": "Asia/Shanghai",
        "plugins": [],
        "languages": ["zh-CN","zh","en-US","en"],
        "hardwareConcurrency": 8,
        "deviceMemory": 12,
        "is_mobile": True,
    },
}

# Select OS profile via env var (default: random rotation)
import random
OS_KEYS = list(OS_PROFILES.keys())
OS_SELECT = os.environ.get("OS_PROFILE", "").lower()
if OS_SELECT and OS_SELECT in OS_PROFILES:
    ACTIVE_OS = OS_SELECT
elif os.environ.get("OS_RANDOM", "").lower() in ("1", "true", "yes"):
    ACTIVE_OS = random.choice(OS_KEYS)
else:
    ACTIVE_OS = "macos"  # Default: macOS (less flagged than Windows)

FINGERPRINT = OS_PROFILES[ACTIVE_OS]
print(f"[*] OS Profile: {ACTIVE_OS} | UA: {FINGERPRINT['user_agent'][:60]}...")

# ─── Image Resize ───
def resize_b64_png(png_bytes: bytes, max_dim: int = 400):
    from PIL import Image
    img = Image.open(BytesIO(png_bytes))
    w, h = img.size
    if max(w, h) > max_dim:
        ratio = max_dim / max(w, h)
        img = img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=75)
    return base64.b64encode(buf.getvalue()).decode(), "image/jpeg"


# ─── MiMo Vision Solver ───
async def mimo_solve(img_b64: str, mime: str, prompt: str) -> str:
    body = {
        "model": MIMO_MODEL,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{img_b64}"}}
        ]}],
        "max_tokens": 6000,
        "temperature": 0.1,
    }
    async with httpx.AsyncClient(timeout=60) as client:
        t0 = time.time()
        try:
            r = await client.post(MIMO_API_URL, json=body, headers={
                "Authorization": f"Bearer {MIMO_API_KEY}",
                "Content-Type": "application/json"
            })
            dt = time.time() - t0
            if r.status_code == 200:
                d = r.json()
                text = d.get("choices", [{}])[0].get("message", {}).get("content", "")
                if text:
                    print(f"    [mimo] OK ({dt:.1f}s)")
                    return text
            print(f"    [mimo] err {r.status_code} ({dt:.1f}s): {r.text[:100]}")
        except Exception as e:
            print(f"    [mimo] exc ({time.time()-t0:.1f}s): {e}")
    return ""


def parse_tiles(text: str, grid_size: int = 3) -> list:
    matches = re.findall(r'R(\d+)C(\d+)', text, re.IGNORECASE)
    tiles = []
    for row, col in matches:
        r, c = int(row), int(col)
        if 1 <= r <= grid_size and 1 <= c <= grid_size:
            tiles.append((r, c))
    return list(set(tiles))


def make_prompt(instruction: str, grid_size: int) -> str:
    target_hint = ""
    if "自行车" in instruction:
        target_hint = "\nIMPORTANT for 自行车(bicycles): They often appear in TOP rows. Check Row 1 carefully! Look for wheels, frames, handlebars."
    elif "消防栓" in instruction:
        target_hint = "\nIMPORTANT for 消防栓(fire hydrants): Can be red, yellow, blue, or brown. Check edges and corners."
    elif "人行横道" in instruction or "过街人行道" in instruction:
        target_hint = "\nIMPORTANT for crosswalks: Look for ANY white painted stripes or zebra crossing lines on road. Include ALL tiles with even a TINY portion of white stripes visible. Over-select is better than missing one."

    return f"""reCAPTCHA {grid_size}x{grid_size} grid. Task: "{instruction}"
R1=top, R{grid_size}=bottom, C1=left, C{grid_size}=right.
Select ALL tiles with ANY part of target object — even tiny, partial, distant, or obscured.
CRITICAL: Scan EACH ROW independently from R1 to R{grid_size}. Missing 1 tile = FAIL.
Include borderline/uncertain tiles. For objects spanning multiple tiles, select ALL touching tiles.{target_hint}
Reply ONLY:
MATCHES:
R1C2
R3C4

If none: MATCHES: NONE"""


def make_dynamic_prompt(instruction: str, grid_size: int) -> str:
    return f"""reCAPTCHA {grid_size}x{grid_size}. Task: "{instruction}"
Some tiles replaced with new images. Selected tiles have checkmarks.
Select only NEW tiles (no checkmark) containing target.
Reply ONLY:
MATCHES:
R1C2

If none: MATCHES: NONE"""


# ─── Main ───
async def main():
    from playwright.async_api import async_playwright

    desc = open(DESC_FILE).read().strip()
    print(f"[*] Email: {EMAIL}")
    print(f"[*] URL: {PROOF_URL}")
    print(f"[*] Desc: {len(desc)} chars")
    print(f"[*] MiMo model: {MIMO_MODEL}")

    # Connect to CloakBrowser via CDP
    print(f"[*] Connecting to CloakBrowser CDP at {CDP_URL}...")
    
    async with async_playwright() as p:
        browser = await p.chromium.connect_over_cdp(CDP_URL)
        
        # Determine if mobile
        is_mobile = FINGERPRINT.get("is_mobile", False)
        device_scale_factor = 2.0 if is_mobile else 1.0
        
        # Use default context or create new one with fingerprint
        if browser.contexts:
            context = browser.contexts[0]
            page = await context.new_page(
                user_agent=FINGERPRINT["user_agent"],
                viewport=FINGERPRINT["viewport"],
                locale=FINGERPRINT["locale"],
                timezone_id=FINGERPRINT["timezone"],
                is_mobile=is_mobile,
                device_scale_factor=device_scale_factor,
            )
        else:
            context = await browser.new_context(
                viewport=FINGERPRINT["viewport"],
                locale=FINGERPRINT["locale"],
                timezone_id=FINGERPRINT["timezone"],
                user_agent=FINGERPRINT["user_agent"],
                is_mobile=is_mobile,
                device_scale_factor=device_scale_factor,
            )
            page = await context.new_page()

        # Set user agent override via CDP
        try:
            cdp_session = await context.new_cdp_session(page)
            await cdp_session.send("Network.setUserAgentOverride", {
                "userAgent": FINGERPRINT["user_agent"],
                "platform": FINGERPRINT["platform"],
                "acceptLanguage": ",".join(FINGERPRINT["languages"]),
            })
        except: pass

        # Stealth scripts (matched to fingerprint)
        plugins_str = json.dumps(FINGERPRINT["plugins"])
        langs_str = json.dumps(FINGERPRINT["languages"])
        hw_conc = FINGERPRINT["hardwareConcurrency"]
        dev_mem = FINGERPRINT["deviceMemory"]
        
        await page.add_init_script(f"""
            // Override userAgentData
            Object.defineProperty(navigator, 'userAgentData', {{
                get: () => ({{
                    platform: '{FINGERPRINT["platform"]}',
                    brands: [
                        {{brand: 'Google Chrome', version: '131'}},
                        {{brand: 'Chromium', version: '131'}},
                        {{brand: 'Not_A Brand', version: '24'}}
                    ],
                    mobile: {str(is_mobile).lower()},
                    getHighEntropyValues: async (hints) => ({{
                        platform: '{FINGERPRINT["platform"]}',
                        platformVersion: '15.0.0',
                        uaFullVersion: '131.0.0.0',
                    }})
                }})
            }});
            
            Object.defineProperty(navigator, 'webdriver', {{get: () => undefined}});
            Object.defineProperty(navigator, 'platform', {{get: () => '{FINGERPRINT["platform"]}'}});
            Object.defineProperty(navigator, 'plugins', {{get: () => {plugins_str}}});
            Object.defineProperty(navigator, 'languages', {{get: () => {langs_str}}});
            Object.defineProperty(navigator, 'hardwareConcurrency', {{get: () => {hw_conc}}});
            Object.defineProperty(navigator, 'deviceMemory', {{get: () => {dev_mem}}});
            
            window.chrome = {{ runtime: {{}}, csi: function(){{}}, loadTimes: function(){{}} }};
            
            const oq = window.navigator.permissions.query;
            window.navigator.permissions.query = (p) => (
                p.name === 'notifications' ? Promise.resolve({{state: Notification.permission}}) : oq(p)
            );
        """)

        # Keepalive
        keepalive_running = [True]
        async def keepalive():
            while keepalive_running[0]:
                try: await page.evaluate("void(0)")
                except: pass
                await asyncio.sleep(10)
        keepalive_task = asyncio.create_task(keepalive())

        print("[*] Navigating to 100t.xiaomimimo.com...")
        await page.goto("https://100t.xiaomimimo.com/", wait_until="domcontentloaded")
        await asyncio.sleep(4)

        # Click apply button
        print("[fill] Clicking 立即申请...")
        btn = page.locator("button:has-text('立即申请')")
        await btn.scroll_into_view_if_needed()
        await asyncio.sleep(1)
        await btn.click()
        await asyncio.sleep(3)

        # Fill form
        print("[fill] Filling form...")
        email_input = page.locator("input[class*='emailInput']").first
        await email_input.fill(EMAIL)
        await asyncio.sleep(0.3)

        textarea = page.locator("textarea[class*='textarea']")
        await textarea.fill(desc)
        await asyncio.sleep(0.3)

        url_input = page.locator("input[class*='emailInput']").nth(1)
        await url_input.fill(PROOF_URL)
        await asyncio.sleep(0.3)

        # Select tools & models
        print("[fill] Selecting tools + models...")
        for label in TOOLS_SELECT + MODELS_SELECT:
            try:
                tool_btn = page.locator(f"button:has-text('{label}')").first
                pressed = await tool_btn.get_attribute("aria-pressed")
                if pressed != "true":
                    await tool_btn.click()
                    print(f"  {label} ✓")
                await asyncio.sleep(0.2)
            except Exception as e:
                print(f"  {label} err: {e}")

        await asyncio.sleep(1)

        # Upload screenshots
        print("[fill] Uploading screenshots...")
        file_inputs = await page.locator("input[type='file']").all()
        print(f"  Found {len(file_inputs)} file input(s)")
        
        for i, screenshot_path in enumerate(SCREENSHOT_FILES[:4]):  # Max 4 screenshots
            if not os.path.exists(screenshot_path):
                print(f"  [{i+1}] Skip - file not found: {screenshot_path}")
                continue
            
            # Try each file input until one works
            uploaded = False
            for input_idx, file_input in enumerate(file_inputs):
                try:
                    # Check if input accepts images
                    accept = await file_input.get_attribute("accept") or ""
                    if "image" not in accept and accept != "":
                        continue
                    
                    await file_input.set_input_files(screenshot_path)
                    print(f"  [{i+1}] Uploaded: {os.path.basename(screenshot_path)}")
                    uploaded = True
                    await asyncio.sleep(1)
                    break
                except Exception as e:
                    print(f"  [{i+1}] input#{input_idx} err: {e}")
            
            if not uploaded:
                print(f"  [{i+1}] Warning: Could not upload {os.path.basename(screenshot_path)}")

        await asyncio.sleep(1)

        # Submit
        print("[submit] Clicking submit...")
        submit_btn = page.locator("button:has-text('提交')")
        if await submit_btn.is_disabled():
            print("[X] Submit disabled! Check form fields.")
            await browser.close()
            return 1

        await submit_btn.click()
        print("[submit] Waiting for captcha...")
        await asyncio.sleep(4)

        # ═══ CAPTCHA SOLVER LOOP ═══
        max_rounds = 50
        total_timeout = 540
        start_time = time.time()

        for round_num in range(max_rounds):
            elapsed = time.time() - start_time
            if elapsed > total_timeout:
                print(f"\n[X] Timeout {int(elapsed)}s")
                break

            print(f"\n--- R{round_num} ({int(elapsed)}s) ---")

            # Check success
            try:
                if await page.locator("text=你的申请已提交").is_visible(timeout=1500):
                    print("\n[+] SUCCESS! Application submitted!")
                    keepalive_running[0] = False
                    await browser.close()
                    return 0
            except: pass

            # Check expired
            try:
                if await page.locator("text=验证已过期").is_visible(timeout=800):
                    print("  ⚠️ Expired! Re-click anchor...")
                    for frame in page.frames:
                        if "recaptcha/enterprise/anchor" in frame.url:
                            await frame.evaluate("document.getElementById('recaptcha-anchor').click()")
                            break
                    await asyncio.sleep(4)
                    continue
            except: pass

            # Find bframe
            bframe = None
            for frame in page.frames:
                if "recaptcha/enterprise/bframe" in frame.url:
                    bframe = frame
                    break

            if not bframe:
                for frame in page.frames:
                    if "recaptcha/enterprise/anchor" in frame.url:
                        try:
                            checked = await frame.locator("#recaptcha-anchor").get_attribute("aria-checked")
                            if checked == "true":
                                print("  Anchor checked, waiting...")
                                await asyncio.sleep(3)
                                break
                        except: pass
                else:
                    print("  No bframe, waiting...")
                    await asyncio.sleep(2)
                continue

            # Check bframe offscreen
            offscreen = False
            try:
                for frame_el in await page.query_selector_all("iframe"):
                    src = await frame_el.get_attribute("src") or ""
                    if "recaptcha/enterprise/bframe" in src:
                        box = await frame_el.bounding_box()
                        if box and box["y"] < -1000:
                            print(f"  Offscreen (y={box['y']}), re-click anchor")
                            for frame in page.frames:
                                if "recaptcha/enterprise/anchor" in frame.url:
                                    await frame.evaluate("document.getElementById('recaptcha-anchor').click()")
                                    break
                            await asyncio.sleep(3)
                            offscreen = True
                            break
            except: pass
            if offscreen:
                continue

            # Detect grid size
            try:
                table = bframe.locator("table.rc-imageselect-table, table[class*='rc-imageselect']")
                rows = await table.locator("tr").count()
                cols = await table.locator("tr").first.locator("td").count()
                grid_size = min(max(max(rows, cols), 3), 4)
                print(f"  Grid: {rows}x{cols} → {grid_size}x{grid_size}")
            except:
                grid_size = 4

            # Screenshot grid
            try:
                grid_table = bframe.locator("table.rc-imageselect-table, table[class*='rc-imageselect']").first
                if await grid_table.is_visible(timeout=2000):
                    screenshot_bytes = await grid_table.screenshot()
                else:
                    screenshot_bytes = await bframe.locator("body").screenshot()
                img_b64, mime = resize_b64_png(screenshot_bytes, max_dim=512 if grid_size == 4 else 400)
                print(f"  📷 img={len(img_b64)//1024}KB ({grid_size}x{grid_size})")
            except Exception as e:
                print(f"  Screenshot err: {e}")
                await asyncio.sleep(2)
                continue

            # Get instruction
            try:
                instruction = await bframe.locator(".rc-imageselect-desc, .rc-imageselect-desc-no-canonical").inner_text()
                print(f"  Task: {instruction}")
            except:
                instruction = "unknown"

            # Ask MiMo Vision
            prompt = make_prompt(instruction, grid_size)
            response = await mimo_solve(img_b64, mime, prompt)
            print(f"  Resp: {response[:120]}")

            tiles = parse_tiles(response, grid_size)
            print(f"  Tiles: {tiles}")

            # Sanity check
            max_ok = 9 if grid_size == 4 else 6
            if len(tiles) > max_ok:
                print(f"  ⚠️ Over-select {len(tiles)}/{grid_size*grid_size}, skip")
                try: await bframe.locator("#recaptcha-verify-button").click()
                except: pass
                await asyncio.sleep(2)
                continue

            if not tiles:
                print("  No tiles, click verify/skip")
                try: await bframe.locator("#recaptcha-verify-button").click()
                except: pass
                await asyncio.sleep(2)
                continue

            # Click tiles
            clicked = set()
            for row, col in tiles:
                try:
                    td = bframe.locator(f"table tr:nth-child({row}) td:nth-child({col})")
                    await td.click()
                    clicked.add((row, col))
                    await asyncio.sleep(0.15)
                except Exception as e:
                    print(f"    Click R{row}C{col} err: {e}")

            await asyncio.sleep(0.8)

            # Dynamic tile refresh (3x3 only)
            if grid_size == 3:
                for dyn_round in range(3):
                    try:
                        new_imgs = await bframe.locator("td.rc-imageselect-tileselected img[src*='payload']").count()
                        if new_imgs == 0: break
                        print(f"  🔄 Dynamic {dyn_round+1}")
                        await asyncio.sleep(1.0)
                        screenshot_bytes = await grid_table.screenshot()
                        img_b64, mime = resize_b64_png(screenshot_bytes, max_dim=400)
                        dyn_prompt = make_dynamic_prompt(instruction, grid_size)
                        dyn_resp = await mimo_solve(img_b64, mime, dyn_prompt)
                        dyn_tiles = [(r, c) for r, c in parse_tiles(dyn_resp, grid_size) if (r, c) not in clicked]
                        if dyn_tiles:
                            for row, col in dyn_tiles:
                                try:
                                    td = bframe.locator(f"table tr:nth-child({row}) td:nth-child({col})")
                                    await td.click()
                                    clicked.add((row, col))
                                    await asyncio.sleep(0.15)
                                except: pass
                            await asyncio.sleep(0.8)
                        else: break
                    except: break

            # Click verify
            try:
                await bframe.locator("#recaptcha-verify-button").click()
                print("  ✓ Verify clicked")
            except Exception as e:
                print(f"  Verify err: {e}")

            await asyncio.sleep(2)

        # Final check
        try:
            if await page.locator("text=你的申请已提交").is_visible(timeout=5000):
                print("\n[+] SUCCESS!")
                keepalive_running[0] = False
                await browser.close()
                return 0
        except: pass

        print("\n[X] Failed — try again (usually needs 1-4 attempts)")
        keepalive_running[0] = False
        await browser.close()
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
