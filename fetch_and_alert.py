import os
import json
import time
import random
import smtplib
import argparse
from datetime import datetime, timezone, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Dict, Any, List, Optional

import requests
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("FORTYGUARD_API_KEY", "").strip()
USE_MOCK = os.getenv("USE_MOCK", "true").lower() == "true" or not API_KEY
BASE_URL = os.getenv("FORTYGUARD_BASE_URL", "https://api.fortyguard.com/v1").rstrip("/")
ENV_URL = os.getenv("FORTYGUARD_ENV_URL", f"{BASE_URL}/env_params")
HEATMAP_URL = os.getenv("FORTYGUARD_HEATMAP_URL", f"{BASE_URL}/heatmap")

EMAIL_ENABLED = os.getenv("EMAIL_ENABLED", "false").lower() == "true"
EMAIL_SENDER = os.getenv("EMAIL_SENDER", "").strip()
EMAIL_APP_PASSWORD = os.getenv("EMAIL_APP_PASSWORD", "").strip()
EMAIL_TO = os.getenv("EMAIL_TO", "").strip()
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "465"))

# FortyGuard uses the 'api-key' header (NOT Authorization: Bearer)
HEADERS = {
    "api-key": API_KEY,
    "Content-Type": "application/json",
}

OUTPUT_PATH = os.path.join("data", "latest.json")
DASHBOARD_URL_DEFAULT = "https://dashboard.fortyguard.com/login"
US_EASTERN = timezone(timedelta(hours=-5))


def load_config() -> Dict[str, Any]:
    """Load locations and settings directly from .env (with safe defaults)."""
    return {
        "user_name": os.getenv("USER_NAME", "Alex"),
        "alert_threshold_celsius": float(os.getenv("ALERT_THRESHOLD_C", "30.0")),
        "aqi_threshold": int(os.getenv("AQI_THRESHOLD", "100")),
        "dashboard_url": os.getenv("DASHBOARD_URL", DASHBOARD_URL_DEFAULT),
        "locations": {
            "morning": {
                "label": os.getenv("MORNING_LABEL", "Home (Queens, NY)"),
                "saved_area_name": os.getenv("MORNING_SAVED_AREA", "Home"),
                "lat": float(os.getenv("MORNING_LAT", "40.7282")),
                "lon": float(os.getenv("MORNING_LON", "-73.7949")),
                "box_delta_deg": float(os.getenv("MORNING_BOX_DELTA", "0.008")),
            },
            "evening": {
                "label": os.getenv("EVENING_LABEL", "Work (Midtown Manhattan, NY)"),
                "saved_area_name": os.getenv("EVENING_SAVED_AREA", "Work"),
                "lat": float(os.getenv("EVENING_LAT", "40.7549")),
                "lon": float(os.getenv("EVENING_LON", "-73.9840")),
                "box_delta_deg": float(os.getenv("EVENING_BOX_DELTA", "0.008")),
            },
        },
    }


def validate_us_coords(slot: str, loc: Dict[str, Any]) -> None:
    """Guardrail: catch invalid, swapped, or non-US coordinates before hitting the API."""
    lat, lon = loc["lat"], loc["lon"]
    label = loc["label"]

    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError(f"[{slot}] Invalid coordinates for '{label}': ({lat}, {lon}).")

    # Catch common lat/lon swap (e.g., negative US longitude entered as latitude)
    if lat < 0 and lon > 0:
        raise ValueError(
            f"[{slot}] Coordinates for '{label}' look swapped: ({lat}, {lon}). "
            f"Did you mean lat={lon}, lon={lat}?"
        )

    # Contiguous US bounding box check (FortyGuard API requires US coordinates)
    if not (24.396308 <= lat <= 49.384358 and -125.0 <= lon <= -66.93457):
        raise ValueError(
            f"[{slot}] Coordinates ({lat}, {lon}) for '{label}' are outside the contiguous US. "
            "FortyGuard live requests require US-based coordinates."
        )


def get_target_date_str() -> str:
    """Use yesterday in US Eastern (UTC-5) so the full 24-hour day is available."""
    return (datetime.now(US_EASTERN) - timedelta(days=1)).strftime("%Y-%m-%d")


def build_polygon(lat: float, lon: float, delta: float) -> List[List[float]]:
    """Build a simple square polygon around (lat, lon) in GeoJSON [lon, lat] order."""
    return [
        [lon - delta, lat - delta],
        [lon + delta, lat - delta],
        [lon + delta, lat + delta],
        [lon - delta, lat + delta],
        [lon - delta, lat - delta],
    ]


def generate_mock_env(slot: str, loc: Dict[str, Any]) -> Dict[str, Any]:
    rng = random.Random(f"{slot}-{datetime.now(timezone.utc).strftime('%Y-%m-%d')}")
    base = 27.5 if slot == "morning" else 31.8
    heat_index = round(base + rng.uniform(-1.5, 2.5), 1)
    return {
        "heat_index_celsius": heat_index,
        "apparent_temperature_celsius": round(heat_index - rng.uniform(0.4, 1.3), 1),
        "wet_bulb_temperature_celsius": round(heat_index - 5.2, 1),
        "relative_humidity_percent": round(rng.uniform(48, 76), 1),
        "precipitation_mm": round(rng.choice([0.0, 0.0, 0.2, 0.5]), 1),
        "cloud_cover_octas": rng.randint(1, 7),
        "solar_ghi": round(rng.uniform(180, 320), 1),
        "solar_dni": round(rng.uniform(450, 720), 1),
        "solar_dhi": round(rng.uniform(25, 65), 1),
        "air_quality_idx": rng.randint(28, 92),
        "pm2p5": rng.randint(25, 65),
        "pm10": rng.randint(10, 35),
        "no2": rng.randint(8, 28),
        "o3": rng.randint(12, 42),
        "so2": rng.randint(1, 5),
        "co": rng.randint(1, 4),
        "co2_ppm": round(rng.uniform(440, 495), 1),
        "methane_ppb": round(rng.uniform(2050, 2180), 1),
        "source": "mock",
    }


def generate_mock_heatmap(slot: str, loc: Dict[str, Any]) -> Dict[str, Any]:
    """Generate a 4x4 grid of GeoJSON heat tiles mimicking FortyGuard map_data."""
    rng = random.Random(f"map-{slot}-{datetime.now(timezone.utc).strftime('%Y-%m-%d')}")
    lat, lon, delta = loc["lat"], loc["lon"], loc.get("box_delta_deg", 0.008)
    steps = 4
    step_size = (2 * delta) / steps
    base = 26.5 if slot == "morning" else 30.8

    features = []
    temps = []
    coolest_tile = None

    for i in range(steps):
        for j in range(steps):
            min_lat = lat - delta + i * step_size
            max_lat = min_lat + step_size
            min_lon = lon - delta + j * step_size
            max_lon = min_lon + step_size
            temp = round(base + rng.uniform(-2.8, 3.2), 1)
            temps.append(temp)

            center_lat = round((min_lat + max_lat) / 2, 5)
            center_lon = round((min_lon + max_lon) / 2, 5)

            if coolest_tile is None or temp < coolest_tile["temperature_c"]:
                coolest_tile = {
                    "temperature_c": temp,
                    "lat": center_lat,
                    "lon": center_lon,
                    "maps_url": f"https://www.google.com/maps?q={center_lat},{center_lon}",
                }

            features.append({
                "type": "Feature",
                "properties": {"temperature_c": temp},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[
                        [min_lon, min_lat],
                        [max_lon, min_lat],
                        [max_lon, max_lat],
                        [min_lon, max_lat],
                        [min_lon, min_lat],
                    ]],
                },
            })

    return {
        "map_data": {"type": "FeatureCollection", "features": features},
        "stats_data": {
            "min_c": round(min(temps), 1),
            "max_c": round(max(temps), 1),
            "mean_c": round(sum(temps) / len(temps), 1),
        },
        "coolest_spot": coolest_tile,
        "source": "mock",
    }


def poll_task(activity_id: str, max_attempts: int = 25, delay: int = 3) -> Optional[Dict[str, Any]]:
    status_url = f"{BASE_URL}/status/{activity_id}"
    for _ in range(max_attempts):
        resp = requests.get(status_url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        full_json = resp.json()
        data = full_json.get("data", {})
        status = str(data.get("status", "")).lower()
        if status in ("completed", "succeeded"):
            return data.get("result") or data
        if status in ("failed", "error"):
            raise RuntimeError(f"FortyGuard task {activity_id} failed: {json.dumps(full_json, indent=2)}")
        time.sleep(delay)
    raise TimeoutError(f"Polling timed out for task {activity_id}.")


def fetch_live_env(loc: Dict[str, Any], slot: str = "morning") -> Dict[str, Any]:
    target_date = get_target_date_str()
    payload = {
        "latitude": loc["lat"],
        "longitude": loc["lon"],
        "temperature": 25.0,
        "date_time": {
            "start_date": target_date,
            "filter_type": 3,
        },
    }
    resp = requests.post(ENV_URL, headers=HEADERS, json=payload, timeout=20)
    resp.raise_for_status()
    body = resp.json()
    activity_id = body.get("activity_id") or body.get("data", {}).get("activity_id")
    res = poll_task(activity_id) if activity_id else (body.get("data") or body)

    hour_idx = 7 if slot == "morning" else 17
    first_loc = (res.get("locations") or [{}])[0]
    params = first_loc.get("parameters", {})
    solar = (first_loc.get("solar_irradiance") or {}).get("clear_sky", {})

    def pick(key: str):
        val = params.get(key)
        if isinstance(val, list) and len(val) > hour_idx:
            return val[hour_idx]
        return val

    return {
        "heat_index_celsius": pick("heat_index_celsius"),
        "apparent_temperature_celsius": pick("apparent_temperature_celsius"),
        "wet_bulb_temperature_celsius": pick("wet_bulb_temperature_celsius"),
        "relative_humidity_percent": pick("relative_humidity_percent"),
        "precipitation_mm": pick("precipitation_mm"),
        "cloud_cover_octas": pick("cloud_cover_octas"),
        "solar_ghi": solar.get("ghi"),
        "solar_dni": solar.get("dni"),
        "solar_dhi": solar.get("dhi"),
        "air_quality_idx": pick("air_quality:idx"),
        "pm2p5": pick("air_quality_pm2p5:idx"),
        "pm10": pick("air_quality_pm10:idx"),
        "no2": pick("air_quality_no2:idx"),
        "o3": pick("air_quality_o3:idx"),
        "so2": pick("air_quality_so2:idx"),
        "co": pick("aqi_us_co"),
        "co2_ppm": pick("co2_ppm"),
        "methane_ppb": pick("methane_ppb"),
        "source": "live",
    }


def fetch_live_heatmap(loc: Dict[str, Any]) -> Dict[str, Any]:
    delta = loc.get("box_delta_deg", 0.008)
    target_date = get_target_date_str()
    payload = {
        "polygon_aoi": {
            "type": "Polygon",
            "coordinates": [build_polygon(loc["lat"], loc["lon"], delta)],
        },
        "date_time": {
            "start_date": target_date,
            "filter_type": 3,
        },
    }
    resp = requests.post(HEATMAP_URL, headers=HEADERS, json=payload, timeout=25)
    resp.raise_for_status()
    body = resp.json()
    activity_id = body.get("activity_id") or body.get("data", {}).get("activity_id")
    if not activity_id:
        raise ValueError("No activity_id returned from Heatmap endpoint.")
    res = poll_task(activity_id) or {}
    return {
        "map_data": res.get("map_data", {"type": "FeatureCollection", "features": []}),
        "stats_data": res.get("stats_data", {}),
        "coolest_spot": None,
        "source": "live",
    }


def build_advice(env: Dict[str, Any], threshold: float, aqi_threshold: int) -> List[str]:
    """Return a list of specific, actionable tips derived from all returned parameters."""
    tips = []
    hi = env.get("heat_index_celsius")
    wb = env.get("wet_bulb_temperature_celsius")
    rh = env.get("relative_humidity_percent")
    rain = env.get("precipitation_mm")
    clouds = env.get("cloud_cover_octas")
    ghi = env.get("solar_ghi")
    aqi = env.get("air_quality_idx")
    pm25 = env.get("pm2p5")
    o3 = env.get("o3")
    no2 = env.get("no2")

    if hi is not None and hi >= threshold:
        tips.append(f"Heat stress alert: Heat index is {hi}°C (above your {threshold}°C limit). Drink water before heading out and stick to shaded streets.")
    if wb is not None and wb >= 24:
        tips.append(f"Muggy recovery warning: Wet-bulb temp is {wb}°C — sweat evaporates slowly, so take shorter breaks in A/C or shade.")
    elif rh is not None and rh >= 80:
        tips.append(f"High humidity ({rh}%): It may feel heavier than the raw temperature suggests; wear breathable layers.")

    if rain is not None and rain >= 0.2:
        tips.append(f"Pack rain gear: Expected precipitation is {rain} mm around your commute hour.")
    if ghi is not None and ghi >= 250 and (clouds is None or clouds <= 4):
        tips.append(f"Strong sun exposure: Clear-sky solar irradiance is {ghi} W/m² — sunglasses and sunscreen are recommended.")

    if aqi is not None and aqi >= aqi_threshold:
        tips.append(f"Elevated air pollution (US AQI {aqi}): Limit heavy outdoor exertion if you are sensitive.")
    elif pm25 is not None and pm25 >= 50:
        tips.append(f"Moderate fine particles (PM2.5 index {pm25}): If biking or walking fast along traffic, a light mask or side street helps.")
    if o3 is not None and o3 >= 50:
        tips.append(f"Ozone is climbing ({o3}): Try to keep strenuous errands earlier or later in the day.")
    if no2 is not None and no2 >= 25:
        tips.append(f"Traffic fumes are noticeable (NO₂ {no2}): Favor park paths or quieter residential blocks over main avenues.")

    if not tips:
        tips.append("Comfortable conditions across heat, rain, and air quality — a great window for walking or outdoor work.")
    return tips


def send_email_alert(
    slot: str,
    loc: Dict[str, Any],
    env: Dict[str, Any],
    stats: Dict[str, Any],
    advice_list: List[str],
    user_name: str,
    dashboard_url: str,
):
    if not EMAIL_ENABLED:
        print("[INFO] EMAIL_ENABLED is false — skipping email notification.")
        return
    if not (EMAIL_SENDER and EMAIL_APP_PASSWORD and EMAIL_TO):
        print("[WARN] Email credentials missing in environment — skipping email.")
        return

    saved_area = loc.get("saved_area_name", slot.title())
    if slot == "morning":
        greeting = f"Good morning, {user_name}"
        subject = f"Good morning, {user_name} — your {loc['label']} brief"
    else:
        greeting = f"Good evening, {user_name}"
        subject = f"Good evening, {user_name} — your {loc['label']} brief"

    tips_html = "".join(f"<li style='margin-bottom:6px;'>{t}</li>" for t in advice_list)

    def row(label: str, val, unit: str = "") -> str:
        display = "N/A" if val is None else f"{val}{unit}"
        return f"<tr><td style='padding:6px 10px;border:1px solid #e2e8f0;color:#475569;'>{label}</td><td style='padding:6px 10px;border:1px solid #e2e8f0;font-weight:600;text-align:right;'>{display}</td></tr>"

    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; color: #0f172a; max-width: 580px; line-height: 1.5;">
      <h2 style="margin-bottom: 4px;">{greeting}</h2>
      <p style="color: #64748b; margin-top: 0; font-size: 14px;">
        Here is what to expect around <strong>{loc['label']}</strong> ({loc['lat']}, {loc['lon']}).
      </p>

      <div style="background: #f0f9ff; border-left: 4px solid #0ea5e9; padding: 12px 16px; margin: 16px 0; border-radius: 0 6px 6px 0;">
        <div style="font-weight: 700; font-size: 13px; text-transform: uppercase; color: #0369a1; margin-bottom: 6px;">What to do</div>
        <ul style="margin: 0; padding-left: 18px; font-size: 14px; color: #0f172a;">
          {tips_html}
        </ul>
      </div>

      <h3 style="font-size: 14px; margin: 18px 0 6px;">Thermal &amp; Comfort</h3>
      <table style="width:100%;border-collapse:collapse;font-size:13px;">
        {row("Heat Index", env.get("heat_index_celsius"), " °C")}
        {row("Feels Like (Apparent Temp)", env.get("apparent_temperature_celsius"), " °C")}
        {row("Wet-Bulb Temp", env.get("wet_bulb_temperature_celsius"), " °C")}
        {row("Relative Humidity", env.get("relative_humidity_percent"), " %")}
        {row("Area Heatmap Range", f"{stats.get('min_c', 'N/A')}°C – {stats.get('max_c', 'N/A')}°C")}
      </table>

      <h3 style="font-size: 14px; margin: 18px 0 6px;">Sky, Rain &amp; Sun</h3>
      <table style="width:100%;border-collapse:collapse;font-size:13px;">
        {row("Precipitation", env.get("precipitation_mm"), " mm")}
        {row("Cloud Cover", env.get("cloud_cover_octas"), " / 8 octas")}
        {row("Clear-Sky Solar (GHI / DNI / DHI)", f"{env.get('solar_ghi', 'N/A')} / {env.get('solar_dni', 'N/A')} / {env.get('solar_dhi', 'N/A')}", " W/m²")}
      </table>

      <h3 style="font-size: 14px; margin: 18px 0 6px;">Air Quality Breakdown</h3>
      <table style="width:100%;border-collapse:collapse;font-size:13px;">
        {row("Overall US AQI", env.get("air_quality_idx"))}
        {row("PM2.5 Index", env.get("pm2p5"))}
        {row("PM10 Index", env.get("pm10"))}
        {row("NO₂ Index", env.get("no2"))}
        {row("O₃ (Ozone) Index", env.get("o3"))}
        {row("SO₂ Index", env.get("so2"))}
        {row("CO (US AQI)", env.get("co"))}
      </table>

      <h3 style="font-size: 14px; margin: 18px 0 6px;">Greenhouse Gases</h3>
      <table style="width:100%;border-collapse:collapse;font-size:13px;">
        {row("CO₂", env.get("co2_ppm"), " ppm")}
        {row("Methane (CH₄)", env.get("methane_ppb"), " ppb")}
      </table>

      <p style="margin-top: 20px;">
        <a href="{dashboard_url}" style="display:inline-block;background:#0f172a;color:#ffffff;text-decoration:none;padding:10px 16px;border-radius:6px;font-size:13px;">
          Open FortyGuard Visual Dashboard →
        </a>
      </p>
      <p style="font-size: 12px; color: #64748b;">
        Select Saved Area <strong>&ldquo;{saved_area}&rdquo;</strong> in the dashboard to inspect hourly simulations for this exact area.
      </p>
    </div>
    """

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = EMAIL_SENDER
    msg["To"] = EMAIL_TO
    msg.attach(MIMEText(html, "html"))

    with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT) as server:
        server.login(EMAIL_SENDER, EMAIL_APP_PASSWORD)
        server.sendmail(EMAIL_SENDER, EMAIL_TO, msg.as_string())
    print(f"[INFO] Email alert sent to {EMAIL_TO}.")


def main():
    parser = argparse.ArgumentParser(description="Fetch FortyGuard data and update data/latest.json")
    parser.add_argument("--slot", choices=["morning", "evening"], default="morning")
    args = parser.parse_args()

    cfg = load_config()
    loc = cfg["locations"][args.slot]
    validate_us_coords(args.slot, loc)

    dashboard_url = cfg.get("dashboard_url", DASHBOARD_URL_DEFAULT)
    now_utc = datetime.now(timezone.utc)
    next_run_utc = (now_utc + timedelta(hours=10 if args.slot == "morning" else 14)).isoformat()

    mode = "mock" if USE_MOCK else "live"
    print(f"[INFO] Running slot='{args.slot}' for '{loc['label']}' in {mode.upper()} mode...")

    if USE_MOCK:
        env_data = generate_mock_env(args.slot, loc)
        heatmap_data = generate_mock_heatmap(args.slot, loc)
    else:
        env_data = fetch_live_env(loc, args.slot)
        heatmap_data = fetch_live_heatmap(loc)

    advice_list = build_advice(
        env_data,
        cfg.get("alert_threshold_celsius", 30.0),
        cfg.get("aqi_threshold", 100),
    )

    output = {
        "updated_at_utc": now_utc.isoformat(),
        "next_run_utc": next_run_utc,
        "slot": args.slot,
        "mode": mode,
        "dashboard_url": dashboard_url,
        "location": loc,
        "environmental": env_data,
        "heatmap": heatmap_data,
        "advice": " ".join(advice_list),
        "advice_tips": advice_list,
    }

    os.makedirs("data", exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)
    print(f"[INFO] Saved snapshot to {OUTPUT_PATH}.")

    send_email_alert(
        args.slot,
        loc,
        env_data,
        heatmap_data.get("stats_data", {}),
        advice_list,
        cfg.get("user_name", "Alex"),
        dashboard_url,
    )


if __name__ == "__main__":
    main()