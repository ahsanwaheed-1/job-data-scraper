import csv
import os
import random
import time
from urllib.parse import urlparse, urljoin
from dotenv import load_dotenv
from playwright.sync_api import (
    sync_playwright,
    TimeoutError as PlaywrightTimeoutError,
    Error as PlaywrightError,
)

# Load environment variables from .env
load_dotenv()

EMAIL = (
    os.getenv("GOOGLE_EMAIL")
    or os.getenv("GLASSDOOR_EMAIL")
    or os.getenv("INDEED_EMAIL")
    or os.getenv("LINKEDIN_EMAIL")
)
PASSWORD = (
    os.getenv("GOOGLE_PASSWORD")
    or os.getenv("GLASSDOOR_PASSWORD")
    or os.getenv("LINKEDIN_PASSWORD")
)
JOB_TITLE = os.getenv("JOB_TITLE", "Python Developer")
JOB_LOCATION = os.getenv("JOB_LOCATION", "").strip()

AUTH_FILE = "auth.json"
CSV_OUTPUT = "glassdoor_jobs.csv"
GLASSDOOR_URL = "https://www.glassdoor.com/recruiter"


def human_delay(min_sec: float = 1.2, max_sec: float = 2.5):
    """Adds randomized pauses to mimic human browsing behavior."""
    time.sleep(random.uniform(min_sec, max_sec))


def complete_login_if_needed(context, page):
    """Checks only if the Sign In button is visible; if so, clicks it and logs in."""
    sign_in_btn = page.locator(
        'xpath=/html/body/div[2]/header/div[2]/div/nav/div/div[3]/button'
    ).first

    if sign_in_btn.count() == 0 or not sign_in_btn.is_visible():
        print("[+] Already authenticated via 'auth.json'!")
        return

    print("[*] Not logged in. Clicking Sign In button...")
    sign_in_btn.click()
    human_delay(2, 3.5)

    print("[*] Clicking 'Continue with Google' and capturing popup window...")
    google_btn = page.locator(
        'xpath=//*[@id="_r_0_"]/div[2]/section/div/div[3]/div/button'
    ).or_(
        page.locator('button:has-text("Continue with Google"):visible')
    ).first

    google_btn.wait_for(state="visible", timeout=20000)

    with context.expect_page(timeout=30000) as popup_info:
        google_btn.click()

    google_popup = popup_info.value
    google_popup.wait_for_load_state("domcontentloaded", timeout=30000)
    human_delay(2, 3)

    saved_account = google_popup.locator(
        f'div[data-identifier="{EMAIL}"]:visible'
    ).or_(
        google_popup.locator(
            'xpath=//*[@id="yDmH0d"]/c-wiz/main/div[2]/div/div/div[1]/span/section[2]/div/div/div/div/ul/li[1]/div/div[1]/div/div[2]'
        )
    ).first

    if saved_account.count() > 0 and saved_account.is_visible():
        print("[*] Saved Google account found. Selecting account...")
        saved_account.click()
        human_delay(2, 3)
    else:
        print("[*] Filling Google email...")
        email_input = google_popup.locator(
            'xpath=//*[@id="identifierId"]'
        ).or_(
            google_popup.locator('input#identifierId:visible, input[type="email"]:visible')
        ).first

        email_input.wait_for(state="visible", timeout=20000)
        email_input.fill(EMAIL)
        human_delay(0.8, 1.5)

        email_next_btn = google_popup.locator(
            'xpath=//*[@id="identifierNext"]/div/button'
        ).or_(
            google_popup.locator('#identifierNext button:visible, button:has-text("Next"):visible')
        ).first
        email_next_btn.click()
        human_delay(2.5, 4)

        print("[*] Filling Google password...")
        pass_input = google_popup.locator(
            'xpath=//*[@id="password"]/div[1]/div/div[1]/input'
        ).or_(
            google_popup.locator('#password input[type="password"]:visible, input[type="password"]:visible')
        ).first

        pass_input.wait_for(state="visible", timeout=25000)
        pass_input.fill(PASSWORD)
        human_delay(0.8, 1.5)

        pass_next_btn = google_popup.locator(
            'xpath=//*[@id="passwordNext"]/div/button'
        ).or_(
            google_popup.locator('#passwordNext button:visible, button:has-text("Next"):visible')
        ).first
        pass_next_btn.click()
        human_delay(3, 5)

    if not google_popup.is_closed():
        continue_btn = google_popup.locator(
            'xpath=//*[@id="yDmH0d"]/c-wiz/main/div[3]/div/div/div[2]/div/div/button'
        ).or_(
            google_popup.locator('button:has-text("Continue"):visible')
        ).first
        try:
            continue_btn.wait_for(state="visible", timeout=60000)
            human_delay(1, 2)
            continue_btn.click()
        except (PlaywrightTimeoutError, PlaywrightError):
            pass

    if not google_popup.is_closed():
        try:
            google_popup.wait_for_event("close", timeout=60000)
        except PlaywrightError:
            pass

    print("[*] Waiting for SSO callback to finish redirecting to glassdoor.com...")
    page.wait_for_url(
        lambda url: "glassdoor.com" in urlparse(url).netloc and "auth" not in urlparse(url).path,
        timeout=90000,
    )
    human_delay(3, 5)

    context.storage_state(path=AUTH_FILE)
    print(f"[+] Session updated and saved to '{AUTH_FILE}'.")


def dismiss_modals(page):
    """Closes Glassdoor's 'Create job alert' or sign-up popup modal if visible."""
    dialog = page.locator('[role="dialog"]:visible, [class*="Modal"]:visible').first
    if dialog.count() > 0:
        close_btn = dialog.locator(
            'button[aria-label*="Close" i], button[aria-label*="close" i], button.CloseButton, [data-test="close-button"], button:has(svg)'
        ).first
        try:
            if close_btn.count() > 0 and close_btn.is_visible():
                close_btn.click(timeout=2000)
                human_delay(0.5, 1.0)
                return
        except Exception:
            pass

        try:
            page.keyboard.press("Escape")
            human_delay(0.5, 1.0)
        except Exception:
            pass


def scrape_glassdoor_jobs():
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

        # 1. Navigate to Glassdoor
        print(f"[*] Navigating to {GLASSDOOR_URL}...")
        page.goto(GLASSDOOR_URL, wait_until="domcontentloaded", timeout=60000)
        human_delay(3, 5)

        complete_login_if_needed(context, page)

        # 2. Open Search Bar (or fall back directly to /Job/index.htm if #sc.keyword doesn't appear after fresh login)
        keyword_input = page.locator(
            'xpath=//*[@id="sc.keyword"]'
        ).or_(
            page.locator('input[id="sc.keyword"]:visible, input[placeholder*="Job title"]:visible, input[placeholder*="Search"]:visible')
        ).first

        use_browse_bar = False
        if keyword_input.count() == 0 or not keyword_input.is_visible():
            print("[*] Clicking header Search button...")
            search_open_btn = page.locator(
                'xpath=/html/body/header/div/nav/div/div[3]/div/button[1] | '
                '/html/body/div[2]/header/div[2]/div/nav/div/div[3]/div/button[1] | '
                '//header//nav/div/div[3]//button[1]'
            ).or_(
                page.locator('header button[aria-label*="Search"]:visible, header button:has-text("Search"):visible')
            ).first

            if search_open_btn.count() > 0 and search_open_btn.is_visible():
                search_open_btn.click()
                human_delay(1.5, 2.5)

            try:
                keyword_input.wait_for(state="visible", timeout=6000)
            except PlaywrightTimeoutError:
                print("[!] Header search input not visible after login; opening Glassdoor Jobs page...")
                page.goto("https://www.glassdoor.com/Job/index.htm", wait_until="domcontentloaded", timeout=60000)
                human_delay(2.5, 4)
                dismiss_modals(page)
                use_browse_bar = True

        # 3. Fill Keyword and optional Location, then press Enter
        if use_browse_bar:
            print(f"[*] Filling job keyword in Jobs search bar: '{JOB_TITLE}'...")
            bar_title = page.locator('xpath=//*[@id="searchBar-jobTitle"]').first
            bar_title.wait_for(state="visible", timeout=20000)
            bar_title.click()
            bar_title.fill("")
            bar_title.fill(JOB_TITLE)
            human_delay(0.8, 1.5)

            if JOB_LOCATION:
                bar_loc = page.locator('xpath=//*[@id="searchBar-location"]').first
                if bar_loc.count() > 0 and bar_loc.is_visible():
                    bar_loc.click()
                    bar_loc.fill("")
                    bar_loc.fill(JOB_LOCATION)
                    human_delay(0.8, 1.5)
                    bar_loc.press("Enter")
                else:
                    bar_title.press("Enter")
            else:
                bar_title.press("Enter")
        else:
            print(f"[*] Filling job keyword: '{JOB_TITLE}'...")
            keyword_input.wait_for(state="visible", timeout=15000)
            keyword_input.click()
            keyword_input.fill("")
            keyword_input.fill(JOB_TITLE)
            human_delay(0.8, 1.5)

            if JOB_LOCATION:
                print(f"[*] Filling location: '{JOB_LOCATION}'...")
                location_input = page.locator(
                    'xpath=//*[@id="sc.location"]'
                ).or_(
                    page.locator('input[id="sc.location"]:visible, input[placeholder*="Location"]:visible')
                ).first

                if location_input.count() > 0 and location_input.is_visible():
                    location_input.click()
                    location_input.fill("")
                    location_input.fill(JOB_LOCATION)
                    human_delay(0.8, 1.5)
                    location_input.press("Enter")
                else:
                    keyword_input.press("Enter")
            else:
                print("[*] No JOB_LOCATION set in .env; submitting keyword search...")
                keyword_input.press("Enter")

        human_delay(3.5, 5)
        dismiss_modals(page)

        # 4. Click "View more jobs", OR fallback to "Browse jobs" (//*[@id="ContentNav"]/li[2]/a)
        print("[*] Checking for 'View more jobs' link...")
        view_more_link = page.locator(
            'xpath=/html/body/div[5]/div/main/div[2]/a[contains(normalize-space(.), "View more jobs")]'
        ).or_(
            page.get_by_role("link", name="View more jobs")
        ).or_(
            page.locator('a:has-text("View more jobs"):visible')
        ).first

        has_view_more = False
        try:
            view_more_link.wait_for(state="visible", timeout=7000)
            has_view_more = True
        except PlaywrightTimeoutError:
            has_view_more = False

        if has_view_more:
            view_more_link.scroll_into_view_if_needed()
            target_href = view_more_link.get_attribute("href")
            human_delay(0.8, 1.5)

            print("[*] Clicking 'View more jobs'...")
            try:
                with context.expect_page(timeout=6000) as new_tab_info:
                    view_more_link.click()
                page = new_tab_info.value
                page.wait_for_load_state("domcontentloaded", timeout=30000)
                print(f"[*] Switched to newly opened jobs tab: {page.url}")
            except PlaywrightTimeoutError:
                page.wait_for_load_state("domcontentloaded", timeout=30000)
                if target_href and "/Job/" not in page.url:
                    full_url = urljoin("https://www.glassdoor.com", target_href)
                    print(f"[*] Navigating directly to jobs URL: {full_url}")
                    page.goto(full_url, wait_until="domcontentloaded", timeout=60000)
        elif not use_browse_bar:
            print("[!] 'View more jobs' not found. Clicking 'Browse jobs'...")
            browse_jobs_link = page.locator('xpath=//*[@id="ContentNav"]/li[2]/a').first
            browse_jobs_link.wait_for(state="visible", timeout=15000)
            browse_jobs_link.click()
            human_delay(2.5, 4)
            dismiss_modals(page)

            print(f"[*] Searching in Browse Jobs bar for '{JOB_TITLE}'...")
            bar_title = page.locator('xpath=//*[@id="searchBar-jobTitle"]').first
            bar_title.wait_for(state="visible", timeout=20000)
            bar_title.click()
            bar_title.fill("")
            bar_title.fill(JOB_TITLE)
            human_delay(0.8, 1.5)

            if JOB_LOCATION:
                bar_loc = page.locator('xpath=//*[@id="searchBar-location"]').first
                if bar_loc.count() > 0 and bar_loc.is_visible():
                    bar_loc.click()
                    bar_loc.fill("")
                    bar_loc.fill(JOB_LOCATION)
                    human_delay(0.8, 1.5)
                    bar_loc.press("Enter")
                else:
                    bar_title.press("Enter")
            else:
                bar_title.press("Enter")

        human_delay(3, 5)
        dismiss_modals(page)

        # 5. Scrape 15 Jobs
        scraped_data = []
        jobs_collected = 0
        target_jobs = 15

        while jobs_collected < target_jobs:
            dismiss_modals(page)

            job_cards = page.locator(
                'xpath=//*[@id="left-column"]/div[2]/ul/li[.//a[contains(@href, "/job-listing/") or @data-test="job-title"]] | '
                '//ul[@data-test="jobsList"]/li[.//a[contains(@href, "/job-listing/") or @data-test="job-title"]] | '
                '//li[contains(@data-test, "jobListing")]'
            )

            try:
                job_cards.first.wait_for(state="visible", timeout=25000)
            except PlaywrightTimeoutError:
                print("[!] No job cards found on page.")
                break

            total_cards = job_cards.count()
            print(f"[*] Found {total_cards} job cards loaded in list.")

            for idx in range(jobs_collected, total_cards):
                if jobs_collected >= target_jobs:
                    break

                print(f"[*] Scraping job {jobs_collected + 1}/{target_jobs} (card #{idx + 1})...")
                try:
                    dismiss_modals(page)
                    card = job_cards.nth(idx)
                    card.scroll_into_view_if_needed(timeout=5000)
                    human_delay(0.5, 1.0)

                    # Grab the job listing URL from the card's anchor tag
                    link_el = card.locator('a[href*="/job-listing/"], a[data-test="job-title"]').first
                    raw_href = link_el.get_attribute("href", timeout=3000) if link_el.count() > 0 else ""
                    job_link = urljoin("https://www.glassdoor.com", raw_href) if raw_href else page.url

                    # Click the card to load the right-hand details pane
                    card.click(timeout=5000)
                    human_delay(2.0, 3.0)
                    dismiss_modals(page)

                    # Job Title from right-pane <h1>
                    title_h1 = page.locator(
                        'xpath=//*[starts-with(@id, "jd-job-title-")] | '
                        '//div[3]/div[2]/div[2]/div/div[1]/div/div[1]/div[2]/header/div[1]/div[1]/div/h1 | '
                        '//header//h1'
                    ).first
                    title_h1.wait_for(state="visible", timeout=8000)
                    job_title = title_h1.inner_text(timeout=3000).strip()

                    # Company Name
                    company_el = page.locator(
                        'xpath=//*[@id="app-navigation"]/div[3]/div[2]/div[2]/div/div[1]/div/div[1]/div[2]/header//h4 | '
                        '//div[@data-test="employer-name"] | '
                        '//header//h4'
                    ).first
                    if company_el.count() == 0:
                        company_el = card.locator('xpath=.//h4 | .//span[contains(@class, "EmployerProfile")]').first
                    company_name = (
                        company_el.inner_text(timeout=3000).strip()
                        if company_el.count() > 0
                        else "N/A"
                    )

                    # Location
                    location_el = page.locator(
                        'xpath=//*[@id="app-navigation"]/div[3]/div[2]/div[2]/div/div[1]/div/div[1]/div[2]/header/div[2]/div[1]/div | '
                        '//*[@data-test="location"]'
                    ).first
                    if location_el.count() == 0:
                        location_el = card.locator('xpath=.//*[@data-test="emp-location"]').first
                    location = (
                        location_el.inner_text(timeout=3000).strip()
                        if location_el.count() > 0
                        else "N/A"
                    )

                    # Salary Range
                    salary_el = page.locator(
                        'xpath=//*[starts-with(@id, "jd-salary-")] | '
                        '//*[@data-test="detailSalary"]'
                    ).first
                    if salary_el.count() == 0:
                        salary_el = card.locator('xpath=.//*[@data-test="detailSalary"]').first
                    salary_range = (
                        salary_el.inner_text(timeout=2500).strip()
                        if salary_el.count() > 0
                        else "N/A"
                    )

                    # Click "Show more" button to expand full job description
                    show_more_btn = page.locator(
                        'xpath=//*[@id="app-navigation"]/div[3]/div[2]/div[2]/div/div[1]/div/section/div[3]/div[1]/section/div/div[2]/button | '
                        '//button[@data-test="show-more-cta"] | '
                        '//section//button[contains(normalize-space(.), "Show more")]'
                    ).first
                    if show_more_btn.count() > 0 and show_more_btn.is_visible():
                        try:
                            show_more_btn.scroll_into_view_if_needed(timeout=2000)
                            show_more_btn.click(timeout=3000)
                            human_delay(0.8, 1.5)
                        except Exception:
                            pass

                    # Job Description
                    desc_el = page.locator(
                        'xpath=//*[@id="app-navigation"]/div[3]/div[2]/div[2]/div/div[1]/div/section/div[3]/div[1]/section/div/div[1] | '
                        '//*[@data-test="jobDescriptionContent"] | '
                        '//div[contains(@class, "JobDetails_jobDescription")]'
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
                        "Salary Range": salary_range,
                        "Job Description": job_desc,
                    })
                    jobs_collected += 1
                    print(f"    -> [{jobs_collected}/15] {job_title} | {company_name} | {location} | {salary_range}")

                except PlaywrightTimeoutError as te:
                    print(f"[!] Timeout on card #{idx + 1}: {te.message.splitlines()[0]}")
                except Exception as e:
                    print(f"[!] Error on card #{idx + 1}: {e}")

            # Click "Show more jobs" at bottom of left column if fewer than 15 cards loaded
            if jobs_collected < target_jobs:
                load_more_btn = page.locator(
                    'button[data-test="load-more"]:visible, button:has-text("Show more jobs"):visible'
                ).first
                if load_more_btn.count() > 0:
                    print("[*] Loading more job cards...")
                    load_more_btn.click()
                    human_delay(3, 5)
                else:
                    print("[!] No more job cards to load.")
                    break

        # 6. Save scraped data to CSV
        if scraped_data:
            fieldnames = [
                "Job Title",
                "Job Link",
                "Company Name",
                "Location",
                "Salary Range",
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
    scrape_glassdoor_jobs()