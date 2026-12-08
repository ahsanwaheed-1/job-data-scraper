import csv
import os
import random
import time
from urllib.parse import urlparse
from dotenv import load_dotenv
from playwright.sync_api import (
    sync_playwright,
    TimeoutError as PlaywrightTimeoutError,
    Error as PlaywrightError,
)

# Load environment variables from .env
load_dotenv()

EMAIL = (
    os.getenv("INDEED_EMAIL")
    or os.getenv("GOOGLE_EMAIL")
    or os.getenv("LINKEDIN_EMAIL")
)
PASSWORD = (
    os.getenv("GOOGLE_PASSWORD")
    or os.getenv("INDEED_PASSWORD")
    or os.getenv("LINKEDIN_PASSWORD")
)
JOB_TITLE = os.getenv("JOB_TITLE", "AI Engineer")
JOB_LOCATION = os.getenv("JOB_LOCATION", "").strip()

AUTH_FILE = "auth.json"
CSV_OUTPUT = "indeed_jobs.csv"

INDEED_HOME = "https://pk.indeed.com/"
INDEED_AUTH_URL = "https://secure.indeed.com/auth?hl=en&co=PK&continue=https%3A%2F%2Fpk.indeed.com%2F"


def human_delay(min_sec: float = 1.2, max_sec: float = 2.8):
    """Adds randomized pauses to mimic human browsing behavior."""
    time.sleep(random.uniform(min_sec, max_sec))


def is_logged_in(page) -> bool:
    """Checks whether the user is currently authenticated on pk.indeed.com."""
    if "secure.indeed.com" in urlparse(page.url).netloc:
        return False

    account_menu = page.locator(
        '[data-gnav-element-name="AccountMenu"]:visible, '
        'button[aria-label*="Account"]:visible, '
        'a[href*="/account/view"]:visible'
    ).first
    return account_menu.count() > 0


def complete_google_oauth(google_page, email: str, password: str):
    """Handles Google Account Chooser OR Email -> Next -> Password -> Next -> 2FA/Continue."""
    google_page.wait_for_load_state("domcontentloaded", timeout=30000)
    human_delay(2, 3)

    # Check if Google already shows a saved account card in Account Chooser
    saved_account = google_page.locator(
        f'div[data-identifier="{email}"]:visible'
    ).or_(
        google_page.locator(
            'xpath=//*[@id="yDmH0d"]/c-wiz/main/div[2]/div/div/div[1]/span/section[2]/div/div/div/div/ul/li[1]/div/div[1]/div/div[2]'
        )
    ).first

    if saved_account.count() > 0 and saved_account.is_visible():
        print("[*] Saved Google account detected. Clicking account...")
        saved_account.click()
        human_delay(2, 3)
    else:
        # 1. Fill Google Email & Click Next
        print("[*] Filling Google email...")
        email_input = google_page.locator(
            'xpath=//*[@id="identifierId"]'
        ).or_(google_page.locator('input#identifierId:visible, input[type="email"]:visible')).first

        email_input.wait_for(state="visible", timeout=25000)
        email_input.fill(email)
        human_delay(0.8, 1.5)

        email_next_btn = google_page.locator(
            'xpath=//*[@id="identifierNext"]/div/button'
        ).or_(google_page.locator('#identifierNext button:visible, button:has-text("Next"):visible')).first
        email_next_btn.click()
        human_delay(2.5, 4)

        # 2. Fill Google Password & Click Next
        print("[*] Filling Google password...")
        pass_input = google_page.locator(
            'xpath=//*[@id="password"]/div[1]/div/div[1]/input'
        ).or_(google_page.locator('#password input[type="password"]:visible, input[type="password"]:visible')).first

        pass_input.wait_for(state="visible", timeout=25000)
        pass_input.fill(password)
        human_delay(0.8, 1.5)

        pass_next_btn = google_page.locator(
            'xpath=//*[@id="passwordNext"]/div/button'
        ).or_(google_page.locator('#passwordNext button:visible, button:has-text("Next"):visible')).first
        pass_next_btn.click()
        human_delay(3, 5)

    # 3. Wait for 2-Step Verification (complete on phone/SMS if prompted) & click Continue
    if not google_page.is_closed() and "accounts.google.com" in urlparse(google_page.url).netloc:
        print("[*] Complete 2-Step Verification if prompted, then waiting for 'Continue' button...")
        continue_btn = google_page.locator(
            'xpath=//*[@id="yDmH0d"]/c-wiz/main/div[3]/div/div/div[2]/div/div/button'
        ).or_(google_page.locator('button:has-text("Continue"):visible')).first

        try:
            # Give up to 90s so you have plenty of time to approve 2FA on your phone
            continue_btn.wait_for(state="visible", timeout=90000)
            human_delay(1, 2)
            print("[*] Clicking Google 'Continue' consent button...")
            continue_btn.click()
        except (PlaywrightTimeoutError, PlaywrightError):
            print("[+] Google OAuth completed or redirected automatically.")


def scrape_indeed_jobs():
    if not EMAIL or not PASSWORD:
        print("[X] Missing INDEED_EMAIL/GOOGLE_EMAIL or GOOGLE_PASSWORD in .env file.")
        return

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

        # Keep native Linux Chrome User-Agent so cf_clearance in auth.json stays valid
        context_kwargs = {
            "viewport": {"width": 1366, "height": 768},
            "locale": "en-US",
        }
        if os.path.exists(AUTH_FILE):
            print(f"[*] Loading saved session & Cloudflare clearance from '{AUTH_FILE}'...")
            context_kwargs["storage_state"] = AUTH_FILE

        context = browser.new_context(**context_kwargs)
        page = context.new_page()

        # Mask navigator.webdriver
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

        # 1. Verify saved session on pk.indeed.com
        logged_in = False
        if os.path.exists(AUTH_FILE):
            print(f"[*] Checking session on {INDEED_HOME}...")
            page.goto(INDEED_HOME, wait_until="domcontentloaded", timeout=60000)
            human_delay(2, 3)
            logged_in = is_logged_in(page)

        # 2. Authenticate if not already logged in
        if not logged_in:
            print(f"[*] Not logged in. Navigating to {INDEED_AUTH_URL}...")
            page.goto(INDEED_AUTH_URL, wait_until="domcontentloaded", timeout=60000)
            human_delay(2, 3)

            if "secure.indeed.com" in urlparse(page.url).netloc:
                # Step A: Fill Email
                print(f"[*] Filling email: {EMAIL}...")
                email_input = page.locator(
                    'xpath=//*[@id="ifl-InputFormField-:passport-ssr-Reqktala:"]'
                ).or_(
                    page.locator('input[id^="ifl-InputFormField-:passport-ssr-"]:visible, input[type="email"]:visible')
                ).first
                email_input.wait_for(state="visible", timeout=25000)
                email_input.fill(EMAIL)
                human_delay(0.8, 1.5)

                # Step B: Click Continue Button
                print("[*] Clicking Continue button...")
                continue_btn = page.locator(
                    'xpath=//*[@id="emailform"]/button[1]'
                ).or_(
                    page.locator('form#emailform button[type="submit"]:visible, button[type="submit"]:visible')
                ).first
                continue_btn.wait_for(state="visible", timeout=15000)
                continue_btn.click()
                human_delay(2, 3.5)

                # Step C: Click 'Continue with Google' Button (handles both popup window and same-tab redirect)
                print("[*] Waiting for 'Continue with Google' button...")
                google_btn = page.locator(
                    'xpath=//*[@id="gsuite-login-google-button"]'
                ).or_(
                    page.locator('button#gsuite-login-google-button:visible, button:has-text("Continue with Google"):visible')
                ).first
                google_btn.wait_for(state="visible", timeout=30000)
                human_delay(0.8, 1.5)
                print("[*] Clicking 'Continue with Google'...")

                google_popup = None
                try:
                    with context.expect_page(timeout=8000) as popup_info:
                        google_btn.click()
                    google_popup = popup_info.value
                except PlaywrightTimeoutError:
                    # Google OAuth opened in the same tab rather than a popup
                    pass

                target_google_page = google_popup if google_popup else page
                complete_google_oauth(target_google_page, EMAIL, PASSWORD)

                # If a popup was used, wait for it to close cleanly
                if google_popup and not google_popup.is_closed():
                    try:
                        google_popup.wait_for_event("close", timeout=60000)
                    except PlaywrightError:
                        pass

                # Step D: Wait for OAuth processing and redirect back to pk.indeed.com
                print("[*] Processing authentication & waiting for redirect to pk.indeed.com...")
                page.wait_for_url(lambda url: "pk.indeed.com" in urlparse(url).netloc, timeout=120000)
                human_delay(3, 5)

            context.storage_state(path=AUTH_FILE)
            print(f"[+] Logged in! Updated session saved to '{AUTH_FILE}'.")
        else:
            print("[+] Already authenticated via 'auth.json'. Resuming directly from search...")

        # Ensure we are on pk.indeed.com
        if "pk.indeed.com" not in urlparse(page.url).netloc:
            page.goto(INDEED_HOME, wait_until="domcontentloaded", timeout=60000)
            human_delay(2, 3)

        # 3. Search for Job Title (and optional Location)
        print(f"[*] Searching for job title: '{JOB_TITLE}'...")
        what_input = page.locator(
            'xpath=//*[@id="text-input-what"]'
        ).or_(page.locator('input#text-input-what:visible, input[name="q"]:visible')).first

        what_input.wait_for(state="visible", timeout=20000)
        what_input.click()
        what_input.fill("")
        what_input.fill(JOB_TITLE)
        human_delay(0.5, 1.2)

        if JOB_LOCATION:
            where_input = page.locator(
                'xpath=//*[@id="text-input-where"]'
            ).or_(page.locator('input#text-input-where:visible, input[name="l"]:visible')).first
            if where_input.count() > 0 and where_input.is_visible():
                print(f"[*] Filling location: '{JOB_LOCATION}'...")
                where_input.click()
                where_input.fill("")
                where_input.fill(JOB_LOCATION)
                human_delay(0.5, 1.2)

        find_jobs_btn = page.locator(
            'xpath=//*[@id="jobsearch"]/div/div[2]/button'
        ).or_(page.locator('form#jobsearch button[type="submit"]:visible, button:has-text("Find jobs"):visible')).first
        find_jobs_btn.click()
        human_delay(3, 5)

        # Dismiss any email-alert popup modal if Indeed shows one
        close_modal = page.locator('button[aria-label="close"]:visible, button[aria-label="Close"]:visible').first
        if close_modal.count() > 0:
            try:
                close_modal.click(timeout=2000)
                human_delay(0.5, 1.0)
            except Exception:
                pass

        # 4. Scrape 15 Jobs
        scraped_data = []
        jobs_collected = 0
        target_jobs = 15

        while jobs_collected < target_jobs:
            job_title_links = page.locator(
                'xpath=//div[@id="mosaic-provider-jobcards"]//ul/li//table/tbody/tr/td/div[1]/h3/a | '
                '//div[@id="mosaic-provider-jobcards"]//ul/li//table/tbody/tr/td/div[1]/h2/a | '
                '//main//ul/li//a[contains(@href, "/rc/clk") or contains(@href, "/viewjob") or @data-jk]'
            )

            try:
                job_title_links.first.wait_for(state="visible", timeout=20000)
            except PlaywrightTimeoutError:
                print("[!] No job cards found on page.")
                break

            total_on_page = job_title_links.count()
            print(f"[*] Found {total_on_page} job listings on current page.")

            for idx in range(total_on_page):
                if jobs_collected >= target_jobs:
                    break

                print(f"[*] Scraping job {jobs_collected + 1}/{target_jobs}...")
                try:
                    title_el = job_title_links.nth(idx)
                    title_el.scroll_into_view_if_needed()
                    human_delay(0.5, 1.0)

                    job_title = title_el.inner_text(timeout=5000).strip()

                    # Click each job title to populate the right-hand details pane
                    title_el.click()
                    human_delay(2, 3.2)

                    # Right-pane container (#rnvjContainerDesktop)
                    pane = page.locator(
                        '#rnvjContainerDesktop:visible, #jobsearch-ViewjobPaneWrapper:visible, div[class*="fastviewjob"]:visible'
                    ).first

                    # Company Name
                    company_el = pane.locator(
                        'xpath=.//div[@data-testid="inlineHeader-companyName"]//a | '
                        './/div[@data-testid="inlineHeader-companyName"] | '
                        './/div[1]/div/div[2]/div/div[1]/a'
                    ).first
                    company_name = (
                        company_el.inner_text(timeout=3000).strip()
                        if company_el.count() > 0
                        else "N/A"
                    )

                    # Location / City
                    location_el = pane.locator(
                        'xpath=.//div[@data-testid="inlineHeader-companyLocation"] | '
                        './/div[1]/div/div[2]/div/div[2]'
                    ).first
                    location = (
                        location_el.inner_text(timeout=3000).strip()
                        if location_el.count() > 0
                        else "N/A"
                    )

                    # Salary Range & Job Type
                    salary_el = pane.locator(
                        'xpath=.//div[@id="salaryInfoAndJobType"]/span[1] | '
                        './/div[1]/div/div[3]/div/div[1]'
                    ).first
                    job_type_el = pane.locator(
                        'xpath=.//div[@id="salaryInfoAndJobType"]/span[2] | '
                        './/div[1]/div/div[3]/div/div[3]'
                    ).first

                    raw_salary = salary_el.inner_text(timeout=2000).strip() if salary_el.count() > 0 else ""
                    raw_type = job_type_el.inner_text(timeout=2000).strip().lstrip("-").strip() if job_type_el.count() > 0 else ""

                    salary_range = "N/A"
                    job_type = "N/A"
                    for val in [raw_salary, raw_type]:
                        if not val:
                            continue
                        lower = val.lower()
                        if any(k in lower for k in ["rs", "pkr", "$", "salary", "month", "year", "hour", "week", "000"]):
                            salary_range = val
                        elif any(k in lower for k in ["full-time", "part-time", "contract", "internship", "temporary", "freelance"]):
                            job_type = val

                    # Job Description
                    desc_el = page.locator(
                        'xpath=//*[@id="rnvjContainerDesktop"]/div/div/div/div/div[2]/div/div/div/div/div/div/div/div[3]/div[3]/div[2] | '
                        '//*[@id="jobDescriptionText"]'
                    ).first
                    job_desc = (
                        desc_el.inner_text(timeout=5000).strip()
                        if desc_el.count() > 0
                        else "N/A"
                    )

                    scraped_data.append({
                        "Job Title": job_title,
                        "Company Name": company_name,
                        "Location": location,
                        "Salary Range": salary_range,
                        "Job Type": job_type,
                        "Job Description": job_desc,
                    })
                    jobs_collected += 1
                    print(f"    -> [{jobs_collected}/15] {job_title} | {company_name} | {location} | {salary_range} | {job_type}")

                except PlaywrightTimeoutError:
                    print(f"[!] Timeout on listing {idx + 1}. Skipping...")
                except Exception as e:
                    print(f"[!] Error on listing {idx + 1}: {e}")

            # Move to Next Page if fewer than 15 jobs were on page 1
            if jobs_collected < target_jobs:
                next_btn = page.locator('a[data-testid="pagination-page-next"]:visible, a[aria-label="Next Page"]:visible').first
                if next_btn.count() > 0:
                    print("[*] Moving to next page of results...")
                    next_btn.click()
                    human_delay(3, 5)
                else:
                    print("[!] No more pages available.")
                    break

        # 5. Save scraped data to CSV
        if scraped_data:
            fieldnames = [
                "Job Title",
                "Company Name",
                "Location",
                "Salary Range",
                "Job Type",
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
    scrape_indeed_jobs()