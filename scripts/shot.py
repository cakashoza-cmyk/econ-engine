"""Capture mobile-light and desktop-dark screenshots of the variable explorer."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from playwright.async_api import async_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765/"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "/workspace/econ-engine-shots")
OUT.mkdir(parents=True, exist_ok=True)


async def main() -> int:
    errors = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        shots = [
            ("mobile", "light", {"width": 390, "height": 844}, True, 2),
            ("desktop", "dark", {"width": 1366, "height": 900}, False, 1),
        ]
        for name, theme, vp, mobile, dsf in shots:
            ctx = await browser.new_context(
                viewport=vp, is_mobile=mobile, device_scale_factor=dsf, color_scheme=theme,
            )
            await ctx.add_init_script(f"localStorage.setItem('ee-theme','{theme}');")
            page = await ctx.new_page()
            page.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            await page.goto(URL, wait_until="networkidle")
            await page.wait_for_selector("#varList button, #detail .value, #buildMeta", timeout=30000)
            await page.wait_for_timeout(1200)
            # open a live variable if the list has one (first button is fine)
            btn = page.locator("#varList button").first
            if await btn.count():
                await btn.click()
                await page.wait_for_timeout(800)
            stem = OUT / f"{name}-{theme}"
            await page.screenshot(path=str(stem) + "-top.png")
            await page.screenshot(path=str(stem) + "-full.png", full_page=True)
            await ctx.close()
        await browser.close()
    print("errors:", errors)
    print("shots:", sorted(p.name for p in OUT.glob("*.png")))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
