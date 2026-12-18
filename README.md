# Personal Heat Companion

A lightweight, personalized **Python + HTML/CSS/JS + GitHub Actions** automation layer powered by **FortyGuard's hyperlocal temperature API**.

---

## The Problem We Are Solving

Standard weather apps show one broad temperature for an entire city—ignoring the reality that one sun-baked avenue can feel drastically hotter and more polluted than a shaded park street two blocks away.

**Personal Heat Companion** turns hyperlocal heat and air-quality data into a clear, human-readable brief **before** you step outside. It is built for:
* **Tourists & Explorers** roaming unfamiliar neighborhoods who want to adjust their walking routes to avoid peak heat.
* **Outdoor Workers, Delivery Riders & Commuters** who spend hours outside and need quick, practical tips on hydration, rain gear, sun exposure, and air quality.
* **Heat-Vulnerable Groups (Especially Elders & Children)** who are more sensitive to prolonged heat stress, high humidity, and poor air quality, and benefit from simple "what to do" guidance ahead of time.

---

## Phase 1: MVP (Current — Technical Setup & Details)

### How It Works
* **Single `.env` Control Panel:** Change your morning/evening location name, latitude, longitude, or alert thresholds directly in `.env` (or GitHub Secrets/Variables) to generate a new hyperlocal map—no code edits or extra `config.json` required.
* **Cached Snapshot (`data/latest.json`):** Every run saves the latest environmental metrics and GeoJSON heatmap into `data/latest.json`, which powers the zero-login web dashboard (`index.html`) on GitHub Pages with a live countdown timer to the next scheduled run—without burning extra API credits when you refresh the page.
* **Email Brief (Now) → WhatsApp (Phase 3):** Sends a natural morning/evening greeting with tailored instructions derived from **all 15+ returned environmental parameters** (thermal comfort, rain/sky, solar irradiance, full AQI breakdown, and greenhouse gases).
* **FortyGuard Visual Dashboard Hand-off:** One-click button to jump into `https://dashboard.fortyguard.com/login` for deep-dive street-level analytics and hourly comparisons.

### Built-In Guardrails
* **Mock-first safety (`USE_MOCK=true`):** Defaults to mock data so you can test the pipeline, emails, and UI with zero credit usage.
* **Coordinate validation (`validate_us_coords()`):** Checks that latitude/longitude values are valid numbers in range, catches common lat/lon swaps (e.g., negative US longitude entered as latitude), and blocks out-of-bounds non-US coordinates before firing a paid request.
* **US Eastern date handling (`UTC-5`):** Always computes the target date in `America/New_York` time to avoid timezone mismatch errors when running from outside the US.
* **Safe failure & secret isolation:** Failed API tasks print the full JSON error and stop before overwriting `data/latest.json` or sending broken emails; `.gitignore` keeps `.env` out of Git.

### Project Structure

```text
fourtyguard/
├── .github/workflows/commute_alert.yml  # Twice-daily cron + manual workflow_dispatch
├── data/latest.json                     # Auto-generated snapshot cache for index.html
├── .env.example                         # Copy to .env to configure keys & locations
├── .gitignore                           # Keeps .env and secrets out of Git
├── fetch_and_alert.py                   # Async API fetcher + guardrails + email notifier
├── index.html                           # Responsive dashboard (GitHub Pages)
└── README.md
```

### Verified API & Credit Budget (1,000,000 Credits / Month)

Both FortyGuard endpoints use an **asynchronous submit-and-poll pattern** authenticated via the **`api-key` header** (not `Authorization: Bearer`):

* `POST /v1/env_params` — returns 24-hour arrays for thermal comfort, sky/rain, solar irradiance, air quality breakdown, and greenhouse gases (**`5,800` credits/call**).
* `POST /v1/heatmap` — returns GeoJSON `map_data` and `stats_data` (**`8,440` credits/call**).
* `GET /v1/status/{activity_id}` — polled until status is `Completed`.

#### Monthly Projection (2× Daily Routine)

| Call Type | Credits / Call | Calls / Month | Monthly Total |
| :--- | :---: | :---: | :---: |
| Heatmap Generation (Morning + Evening) | `8,440` | 60 (2/day) | **506,400** (`50.6%`) |
| Environment Parameter Analysis (Morning + Evening) | `5,800` | 60 (2/day) | **348,000** (`34.8%`) |
| **Total** | — | **120** | **854,400** (`85.4%`) |
| **Remaining Buffer** | — | — | **145,600** (`14.6%`) |

> **Tip:** To keep a larger buffer for on-demand testing, shrink `MORNING_BOX_DELTA` / `EVENING_BOX_DELTA` in `.env` (e.g., from `0.008` to `0.004`) or run the heatmap once per day while keeping both morning and evening `env_params` checks.

### Quick Start (Mock-First Workflow)

1. **Install dependencies:**
   ```bash
   pip install requests python-dotenv
   ```
2. **Create your local `.env`:**
   ```bash
   cp .env.example .env
   ```
3. **Run a local mock test:**
   ```bash
   python fetch_and_alert.py --slot morning
   ```
4. **Serve the dashboard locally:**
   ```bash
   python -m http.server 8000
   ```
   Open `http://localhost:8000` in your browser.

### Switching to the Live FortyGuard API

1. **Local `.env` configuration (API keys, email, and locations in one file):**
   ```env
   FORTYGUARD_API_KEY=your_actual_api_key_here
   USE_MOCK=false

   FORTYGUARD_BASE_URL=https://api.fortyguard.com/v1
   FORTYGUARD_ENV_URL=https://api.fortyguard.com/v1/env_params
   FORTYGUARD_HEATMAP_URL=https://api.fortyguard.com/v1/heatmap

   USER_NAME=Alex
   ALERT_THRESHOLD_C=30.0
   AQI_THRESHOLD=100

   MORNING_LABEL=Home (Queens, NY)
   MORNING_SAVED_AREA=Home
   MORNING_LAT=40.7282
   MORNING_LON=-73.7949
   MORNING_BOX_DELTA=0.008

   EVENING_LABEL=Work (Midtown Manhattan, NY)
   EVENING_SAVED_AREA=Work
   EVENING_LAT=40.7549
   EVENING_LON=-73.9840
   EVENING_BOX_DELTA=0.008

   EMAIL_ENABLED=true
   EMAIL_SENDER=your_email@gmail.com
   EMAIL_APP_PASSWORD=your_16_char_app_password
   EMAIL_TO=recipient_email@gmail.com
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=465
   ```
2. **Test live on-demand before enabling cron:**
   ```bash
   python fetch_and_alert.py --slot morning
   ```
   Verify the email arrives and `index.html` switches to the **`LIVE API`** badge.
3. **GitHub Actions Secrets & Variables:**
   Add `USE_MOCK`, `FORTYGUARD_API_KEY`, and email settings under **Settings → Secrets and variables → Actions**.
4. **Enable GitHub Pages:**
   Go to **Settings → Pages → Deploy from branch (`main`, `/ (root)`)**.

### Syncing With the FortyGuard Visual Dashboard

* **Do NOT store your Visual Dashboard login password** in `.env` or GitHub Secrets. It is strictly for manual browser logins at `https://dashboard.fortyguard.com/login`.
* Save your exact Home and Work areas from `.env` once inside the dashboard under **Saved Areas** (`"Home"` and `"Work"`).
* Use the **Copy Coords** and **Open Visual Dashboard →** buttons beside the heatmap in `index.html` to jump straight to the matching Saved Area for detailed hourly simulations and historical comparisons.

---

## Phase 2: Self-Service Controls & Usage Transparency

### Scenario

Alex wants control over **where** and **when** updates happen—without opening code files or editing schedules manually. One afternoon, Alex's shift moves to a different neighborhood and starts an hour earlier. Alex opens the web app, updates the Work location pin and morning alert time in a simple settings panel, taps **"Run Check Now"** to preview the new area immediately, and glances at a clear **Monthly Checks Remaining** bar to see how many refreshes are left before the monthly limit. A quick collapsible guide right inside the app walks Alex through matching those new coordinates inside the FortyGuard Visual Dashboard.

### Features

* **Editable Location & Schedule:** Change Home/Work locations and pick preferred morning and evening update times directly from the app.
* **On-Demand "Run Check Now":** Trigger a fresh environmental and heatmap check whenever needed instead of waiting for the next scheduled brief.
* **Remaining Monthly Checks Counter:** Clearly displays how many check iterations remain before hitting the monthly allowance, with a simple progress indicator and friendly low-balance warnings.
* **Built-In Dashboard Setup Guide:** A collapsible, step-by-step instruction panel inside the app showing how to sync updated coordinates with Saved Areas in the FortyGuard Visual Dashboard.

---

## Phase 3: Final Iteration — A Day in Alex's Life

### Scenario

Instead of checking multiple weather apps or digging through maps before heading outside, the final iteration turns the Heat Companion into an effortless, mobile-first daily habit. Here is what a typical day looks like for **Alex**, an outdoor worker commuting from Queens to Midtown Manhattan (or a tourist exploring the city with elders or children):

* **7:00 AM — Morning Departure (Direct WhatsApp Brief):**
  While grabbing coffee, Alex gets a friendly **WhatsApp message** instead of an email: *"Good morning, Alex! Heat index around Queens is 28°C with elevated humidity (78%) and a light rain chance. Pack a breathable layer and a small umbrella. Tap here for the coolest walking route to the station."* If a coworker or family member asks about the weather, Alex simply forwards the message in one tap.
* **12:30 PM — Midday Break (Instant Refresh & Coolest Spot Pin):**
  The sun feels harsher than expected during Alex's outdoor shift. Alex opens the app, taps **"Refresh Now"** for an instant live check of the immediate block, and sees a **Coolest Spot Nearby** pin highlighting a shaded park area two blocks away that is 3°C cooler. One tap opens it directly in Google Maps for a comfortable lunch break.
* **5:00 PM — Evening Return (Temperature-Aware Routing):**
  Before heading home from Midtown, a second **WhatsApp brief** arrives with the evening air-quality breakdown and a **temperature-aware route**—steering Alex away from hot, congested main avenues toward cooler, tree-lined side streets.
* **Weekend — Effortless Adjustments (Profiles & Smart Protection):**
  Alex plans to work at a different site next week. Opening the settings panel, Alex drags the Work pin to the new neighborhood, switches alert preferences for the new role, and relies on built-in smart protection to avoid duplicate checks and stretch the monthly limit automatically.

### Features

* **Direct WhatsApp Notifications:** Natural, mobile-first morning and evening briefs delivered right to WhatsApp and easy to forward to coworkers or family.
* **Instant On-Demand Refresh:** Live, immediate updates for the current location with no waiting.
* **Coolest-Spot Pinpointing:** Highlights the coolest nearby spot with a one-tap maps link for breaks and walks.
* **Temperature-Aware Routing:** Suggests cooler, more comfortable walking or commuting routes between Home and Work.
* **Personalized User Profiles:** Tailored advice modes for *Outdoor Workers*, *Delivery Riders*, and *Tourists*.
* **Smart Caching & Credit Guard:** Automatically prevents duplicate checks for the same area and pauses gracefully if monthly limits are approached.