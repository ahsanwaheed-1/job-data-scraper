import asyncio
import json
import shutil
import nodriver as uc


async def main():
    # Auto-detect installed Chrome/Chromium binary on Ubuntu
    chrome_path = (
        shutil.which("google-chrome")
        or shutil.which("google-chrome-stable")
        or shutil.which("chromium-browser")
        or shutil.which("chromium")
    )

    browser = await uc.start(
        browser_executable_path=chrome_path,
        no_sandbox=True,
        browser_args=["--disable-dev-shm-usage", "--window-size=1366,768"],
    )

    page = await browser.get("https://pk.indeed.com/")
    print("[*] Solve Cloudflare & log into Indeed/Glassdoor in Chrome (waiting 180 seconds)...")
    await asyncio.sleep(180)

    origin = await page.evaluate("window.location.origin")
    cookies = await browser.cookies.get_all()

    cookies_formatted = [
        {
            "name": c.name,
            "value": c.value,
            "domain": c.domain,
            "path": c.path,
            "expires": c.expires if c.expires is not None else -1.0,
            "httpOnly": c.http_only,
            "secure": c.secure,
            "sameSite": c.same_site.name.capitalize() if c.same_site else "Lax",
        }
        for c in cookies
    ]

    local_storage_items = await page.get_local_storage()
    local_storage = [
        {"name": key, "value": value}
        for key, value in local_storage_items.items()
    ]

    data = {
        "cookies": cookies_formatted,
        "origins": [
            {
                "origin": origin,
                "localStorage": local_storage,
            }
        ],
    }

    with open("auth.json", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

    print("[+] Successfully exported cookies & localStorage to auth.json!")
    await asyncio.sleep(5)
    browser.stop()


if __name__ == "__main__":
    uc.loop().run_until_complete(main())