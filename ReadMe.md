# Multi-Platform Job Board Scraper (Indeed, Glassdoor & LinkedIn)

A lightweight, CLI-driven Python scraping suite built with **Playwright** and **nodriver** to extract structured job listings from **Indeed**, **Glassdoor**, and **LinkedIn** directly into clean CSV files—while bypassing Cloudflare Turnstile and repetitive SSO/2FA prompts through persistent browser session states.

---

## Project Structure

```text
Jobs_scraper/
├── generate_auth.py        # Generates Cloudflare clearance & persistent session (auth.json) via nodriver
├── indeed_scraper.py       # Scrapes 15 job listings from pk.indeed.com -> indeed_jobs.csv
├── glassdoor_scraper.py    # Scrapes 15 job listings from glassdoor.com -> glassdoor_jobs.csv
├── linkedin_scraper.py     # Scrapes 15 job listings from linkedin.com -> linkedin_jobs.csv
├── requirements.txt        # Python dependencies
├── .env.example            # Environment variable template
├── .gitignore              # Excludes session files, browser profiles, venv, .env, and CSV outputs
└── ReadMe.md               # Project documentation
```

---

## How `auth.json` & Session Persistence Work

Modern job boards (especially **Indeed** and **Glassdoor**, which share a unified SSO backend) use Cloudflare Turnstile, TLS fingerprinting, and device checks that block standard headless browsers.

1. **Session Generation (`generate_auth.py`):**
   * Launches a real, unpatched Chrome instance using `nodriver` so Cloudflare Turnstile challenges can be passed cleanly.
   * Exports all authenticated cookies (including `cf_clearance`) and `localStorage` tokens into `auth.json` (and `linkedin_auth.json` for LinkedIn).
2. **Fingerprint Consistency Across Scrapers:**
   * `indeed_scraper.py` and `glassdoor_scraper.py` load `auth.json` via Playwright's `storage_state="auth.json"` using the local system Chrome binary (`channel="chrome"`) and native Linux User-Agent.
   * Keeping the User-Agent and browser channel identical between `generate_auth.py` and the Playwright scrapers prevents Cloudflare from invalidating `cf_clearance`.
3. **Automatic SSO Fallback & Refresh:**
   * If `auth.json` or `linkedin_auth.json` is missing or expired, the scrapers automatically execute the login/Google OAuth flow, wait for any manual 2-Step Verification prompt, and overwrite the session file with fresh cookies upon completion.
4. **In-Place Split-Pane Extraction:**
   * Rather than opening 15 separate job URLs (which triggers rate limits and bot detection), all three scrapers iterate down the search results list, select each job card in place to populate the right-hand details pane, expand truncated `"Show more"` / `"See more"` descriptions, and extract full metadata.

---

## Setup & Installation

### 1. Prerequisites
* **Python 3.10+** (tested on Ubuntu Linux with Python 3.13)
* **Google Chrome** installed locally (`google-chrome`)

### 2. Create Virtual Environment & Install Dependencies
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

### 3. Configure Environment Variables
Copy `.env.example` to `.env` and fill in your credentials and target search query:
```bash
cp .env.example .env
```

---

## Usage

### Step 1: Generate Initial Auth Session (First-Time Setup or When Expired)
```bash
python generate_auth.py
```
Complete any Turnstile/login prompt in the browser window; once finished, `auth.json` will be saved in the project root.

### Step 2: Run the Scrapers
Each script runs independently and exports up to 15 structured job records into its respective CSV file:

* **Indeed (`indeed_jobs.csv`):**
  ```bash
  python indeed_scraper.py
  ```
* **Glassdoor (`glassdoor_jobs.csv`):**
  ```bash
  python glassdoor_scraper.py
  ```
* **LinkedIn (`linkedin_jobs.csv`):**
  ```bash
  python linkedin_scraper.py
  ```

---

## Output Schema

| Scraper | Output File | Extracted Columns |
| :--- | :--- | :--- |
| `indeed_scraper.py` | `indeed_jobs.csv` | `Job Title`, `Company Name`, `Location`, `Salary Range`, `Job Type`, `Job Description` |
| `glassdoor_scraper.py` | `glassdoor_jobs.csv` | `Job Title`, `Job Link`, `Company Name`, `Location`, `Salary Range`, `Job Description` |
| `linkedin_scraper.py` | `linkedin_jobs.csv` | `Job Title`, `Job Link`, `Company Name`, `Location`, `Job Type`, `Job Time`, `Job Description` |

---

## Security Note
Never commit `.env`, `auth.json`, `*_auth.json`, or browser profile directories (`chrome_profile/`, `linkedin_browser_profile/`) to version control, as they contain active authentication cookies and credentials. These are ignored automatically via `.gitignore`.