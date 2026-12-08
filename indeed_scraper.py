import csv
import os
import random
import time
from urllib.parse import quote_plus, urljoin
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

# Load environment variables from .env
load_dotenv()

EMAIL = os.getenv("LINKEDIN_EMAIL") or os.getenv("GOOGLE_EMAIL")
PASSWORD = os.getenv("LINKEDIN_PASSWORD")
JOB_TITLE = os.getenv("JOB_TITLE", "AI Engineer")
JOB_LOCATION = os.getenv("JOB_LOCATION", "").strip()

AUTH_FILE = "linkedin_auth.json"
CSV_OUTPUT = "linkedin_jobs.csv"

LINKEDIN_FEED = "https://www.linkedin.com/feed/"
LINKEDIN_LOGIN = "https://www.linkedin.com/login"

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


def human_delay(min_sec: float = 1.2, max_sec: float = 2.4):
    """Adds randomized pauses to mimic human browsing behavior."""
    time.sleep(random.uniform(min_sec, max_sec))


def is_logged_in(page) -> bool:
    """Checks whether the LinkedIn session is currently authenticated."""
    url = page.url.lower()
    if "/login" in url or "/checkpoint" in url or "/uas/" in url:
        return False

    nav_indicator = page.locator(
        'header.global-nav:visible, '
        'nav[aria-label="Primary Navigation"]:visible, '
        'button.global-nav__primary-link-me-menu-trigger:visible, '
        'input[placeholder*="Search"]:visible'
    ).first
    return nav_indicator.count() > 0


def build_search_results_url(keyword: str, location: str = "") -> str:
    """Builds the LinkedIn search-results split-pane URL (no start= pagination)."""
    url = f"https://www.linkedin.com/jobs/search-results/?keywords={quote_plus(keyword)}"
    if location:
        url += f"&location={quote_plus(location)}"
    return url


def scrape_linkedin_jobs():
    print(f"[*] Using User-Agent: {USER_AGENT}")

    with sync_playwright() as p:
        launch_kwargs = {
            "headless": False,
            "args": [
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
            ],
        }
        try:
            browser = p.chromium.launch(channel="chrome", **launch_kwargs)
        except Exception:
            browser = p.chromium.launch(**launch_kwargs)

        context_kwargs = {
            "user_agent": USER_AGENT,
            "viewport": {"width": 1366, "height": 768},
            "locale": "en-US",
        }
        if os.path.exists(AUTH_FILE):
            print(f"[*] Loading saved session from '{AUTH_FILE}'...")
            context_kwargs["storage_state"] = AUTH_FILE

        context = browser.new_context(**context_kwargs)
        page = context.new_page()

        # Mask navigator.webdriver
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

        # 1. Verify authentication on LinkedIn Feed
        print("[*] Navigating to linkedin.com/feed/...")
        page.goto(LINKEDIN_FEED, wait_until="domcontentloaded", timeout=60000)
        human_delay(2.5, 4)

        if not is_logged_in(page):
            print("[*] Not logged in. Navigating to LinkedIn login...")
            if "/login" not in page.url:
                page.goto(LINKEDIN_LOGIN, wait_until="domcontentloaded", timeout=60000)
                human_delay(2, 3)

            if EMAIL and PASSWORD:
                email_input = page.locator('input#username:visible, input[name="session_key"]:visible').first
                if email_input.count() > 0:
                    email_input.fill(EMAIL)
                    human_delay(0.6, 1.2)
                    pass_input = page.locator('input#password:visible, input[name="session_password"]:visible').first
                    pass_input.fill(PASSWORD)
                    human_delay(0.6, 1.2)
                    page.locator('button[type="submit"]:visible').first.click()

            print("[*] Complete any 2FA / verification checkpoint in browser if prompted...")
            page.wait_for_url("**/feed/**", timeout=120000)
            human_delay(2, 3)
            context.storage_state(path=AUTH_FILE)
            print(f"[+] Login session saved to '{AUTH_FILE}'.")
        else:
            print("[+] Already authenticated via saved session. Resuming from search...")

        # 2. Open LinkedIn Jobs Search Results (staying strictly on /jobs/search-results/)
        search_url = build_search_results_url(JOB_TITLE, JOB_LOCATION)
        print(f"[*] Opening job search results: {search_url}")
        page.goto(search_url, wait_until="domcontentloaded", timeout=60000)
        human_delay(3.5, 5)

        # 3. Locate repeating job cards inside the left pane (#workspace/div/div[2]/div/div[1])
        left_pane = page.locator('xpath=//*[@id="workspace"]/div/div[2]/div/div[1]').first
        left_pane.wait_for(state="visible", timeout=20000)

        left_cards = left_pane.locator(
            'xpath=.//div[.//button[contains(@aria-label, "Dismiss") or contains(@aria-label, "dismiss")] '
            'and count(.//button[contains(@aria-label, "Dismiss") or contains(@aria-label, "dismiss")]) = 1]'
        )
        if left_cards.count() == 0:
            left_cards = left_pane.locator('xpath=.//li[.//p] | .//div[@data-job-id]')

        try:
            left_cards.first.wait_for(state="visible", timeout=20000)
        except PlaywrightTimeoutError:
            print("[!] No job cards found in left pane.")
            browser.close()
            return

        print(f"[*] Initial job cards rendered in left pane: {left_cards.count()}")

        scraped_data = []
        seen_links = set()
        target_jobs = 15
        card_idx = 0

        while len(scraped_data) < target_jobs:
            total_cards = left_cards.count()

            # Scroll down inside the left pane to render more cards on the same page
            if card_idx >= total_cards:
                if total_cards > 0:
                    left_cards.nth(total_cards - 1).scroll_into_view_if_needed(timeout=4000)
                    human_delay(1.5, 2.5)
                if left_cards.count() <= total_cards:
                    print("[!] Reached end of rendered job cards on this search results page.")
                    break
                total_cards = left_cards.count()

            try:
                card = left_cards.nth(card_idx)
                card_idx += 1

                card.scroll_into_view_if_needed(timeout=4000)
                human_delay(0.4, 0.8)

                # Click the left card container (away from any <a> or 'X' button) so the right pane updates in-place
                card.click(position={"x": 90, "y": 35}, timeout=5000)
                human_delay(1.8, 2.8)

                # Guard: never allow navigating away to /jobs/view/
                if "/jobs/view/" in page.url:
                    page.go_back(wait_until="domcontentloaded", timeout=30000)
                    human_delay(2, 3)
                    continue

                # 1. Job Link (from right-pane header)
                link_el = page.locator(
                    'xpath=//*[@id="workspace"]/div/div[2]/div/div[2]/div/div[2]/div/div/div/div/div[1]/div/div[2]/div/div[1]/div[2]/div/p/a[1]'
                ).first
                raw_href = link_el.get_attribute("href", timeout=4000) if link_el.count() > 0 else ""
                job_link = (
                    urljoin("https://www.linkedin.com", raw_href.split("?")[0])
                    if raw_href
                    else f"job_card_{card_idx}"
                )

                if job_link in seen_links:
                    continue
                seen_links.add(job_link)

                print(f"[*] Scraping job {len(scraped_data) + 1}/{target_jobs} (card #{card_idx})...")

                # 2. Job Title
                title_el = page.locator(
                    'xpath=//*[@id="workspace"]/div/div[2]/div/div[2]/div/div[2]/div/div/div/div/div[1]/div/div[2]/div/div[1]/div[2]/div/p'
                ).first
                job_title = (
                    title_el.inner_text(timeout=4000).strip().splitlines()[0].strip()
                    if title_el.count() > 0
                    else "N/A"
                )

                # 3. Company Name
                company_el = page.locator(
                    'xpath=//*[@id="workspace"]/div/div[2]/div/div[2]/div/div[2]/div/div/div/div/div[1]/div/div[2]/div/div[1]/div[1] | '
                    '//*[@id="workspace"]/div/div[2]/div/div[2]//a[contains(@href, "/company/")]'
                ).first
                company_name = (
                    company_el.inner_text(timeout=3000).strip().splitlines()[0].strip()
                    if company_el.count() > 0
                    else "N/A"
                )

                # 4. Location
                location_el = page.locator(
                    'xpath=//*[@id="workspace"]/div/div[2]/div/div[2]/div/div[2]/div/div/div/div/div[1]/div/div[2]/div/div[1]/p/span[1]'
                ).first
                location = (
                    location_el.inner_text(timeout=3000).strip()
                    if location_el.count() > 0
                    else "N/A"
                )

                # 5. Job Type (On-site / Remote / Hybrid)
                job_type_el = page.locator(
                    'xpath=//*[@id="workspace"]/div/div[2]/div/div[2]/div/div[2]/div/div/div/div/div[1]/div/div[2]/div/div[2]/div[1]'
                ).first
                job_type = (
                    job_type_el.inner_text(timeout=2500).strip()
                    if job_type_el.count() > 0
                    else "N/A"
                )

                # 6. Job Time (Full-time / Part-time)
                job_time_el = page.locator(
                    'xpath=//*[@id="workspace"]/div/div[2]/div/div[2]/div/div[2]/div/div/div/div/div[1]/div/div[2]/div/div[2]/div[2]'
                ).first
                job_time = (
                    job_time_el.inner_text(timeout=2500).strip()
                    if job_time_el.count() > 0
                    else "N/A"
                )

                # Expand "See more" if description is collapsed
                see_more_btn = page.locator(
                    'xpath=//*[@id="workspace"]/div/div[2]/div/div[2]//button[contains(normalize-space(.), "See more") or contains(normalize-space(.), "more")]'
                ).first
                if see_more_btn.count() > 0 and see_more_btn.is_visible():
                    try:
                        see_more_btn.click(timeout=2000)
                        human_delay(0.4, 0.8)
                    except Exception:
                        pass

                # 7. Job Description
                desc_el = page.locator(
                    'xpath=//*[@id="workspace"]/div/div[2]/div/div[2]/div/div[2]/div/div/div/div/div[3]/div[3]/div/div/div[3]'
                ).first
                job_desc = (
                    desc_el.inner_text(timeout=5000).strip()
                    if desc_el.count() > 0
                    else "N/A"
                )

                scraped_data.append({
                    "Job Title": job_title,
                    "Job Link": job_link,
                    "Company Name": company_name,
                    "Location": location,
                    "Job Type": job_type,
                    "Job Time": job_time,
                    "Job Description": job_desc,
                })
                print(
                    f"    -> [{len(scraped_data)}/15] {job_title} | {company_name} | "
                    f"{location} | {job_type} | {job_time}"
                )

            except PlaywrightTimeoutError as te:
                print(f"[!] Timeout on card #{card_idx}: {te.message.splitlines()[0]}")
            except Exception as e:
                print(f"[!] Error on card #{card_idx}: {e}")

        # 4. Save scraped data to CSV
        if scraped_data:
            fieldnames = [
                "Job Title",
                "Job Link",
                "Company Name",
                "Location",
                "Job Type",
                "Job Time",
                "Job Description",
            ]
            with open(CSV_OUTPUT, "w", newline="", encoding="utf-8") as csvfile:
                writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(scraped_data)
            print(f"\n[+] Successfully saved {len(scraped_data)} jobs to '{CSV_OUTPUT}'.")
        else:
            print("\n[!] No job data was scraped.")

        context.storage_state(path=AUTH_FILE)
        browser.close()


if __name__ == "__main__":
    scrape_linkedin_jobs()