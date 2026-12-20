import math
import os
import requests
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse

app = FastAPI(title="DELGERMURUN Rescue AI")

HEADERS = {"User-Agent": "DELGERMURUN-Rescue-AI/1.0 (student-project)"}

def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return int(round(r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))))

def format_dist(meters: int) -> str:
    if meters < 1000:
        return f"{meters} м"
    return f"{meters / 1000:.2f} км"

@app.get("/api/ip-location")
def ip_location():
    for url in ("https://ipwho.is/", "https://ipapi.co/json/"):
        try:
            r = requests.get(url, timeout=6, headers=HEADERS)
            r.raise_for_status()
            d = r.json()
            if "latitude" in d and "longitude" in d and d.get("success", True):
                return {
                    "ok": True,
                    "source": "IP",
                    "lat": float(d["latitude"]),
                    "lon": float(d["longitude"]),
                    "city": d.get("city") or "",
                    "region": d.get("region") or "",
                    "country": d.get("country") or "",
                }
        except Exception:
            continue
    return JSONResponse({"ok": False, "error": "IP байршил тодорхойлж чадсангүй."}, status_code=502)

@app.get("/api/reverse-geocode")
def reverse_geocode(lat: float, lon: float):
    try:
        r = requests.get(
            "https://nominatim.openstreetmap.org/reverse",
            params={
                "lat": lat,
                "lon": lon,
                "format": "jsonv2",
                "addressdetails": 1,
                "accept-language": "mn,en",
            },
            headers=HEADERS,
            timeout=8,
        )
        r.raise_for_status()
        d = r.json()
        addr = d.get("address") or {}
        country = addr.get("country") or ""
        region = addr.get("state") or addr.get("province") or addr.get("region") or ""
        city = addr.get("city") or addr.get("town") or addr.get("village") or addr.get("county") or ""
        district = (
            addr.get("city_district")
            or addr.get("borough")
            or addr.get("district")
            or addr.get("suburb")
            or ""
        )
        khoroo = (
            addr.get("quarter")
            or addr.get("neighbourhood")
            or addr.get("residential")
            or addr.get("hamlet")
            or ""
        )
        return {
            "ok": True,
            "country": country,
            "region": region,
            "city": city,
            "district": district,
            "khoroo": khoroo,
            "display_name": d.get("display_name") or "",
        }
    except Exception as e:
        return JSONResponse({"ok": False, "error": f"Хаягийн мэдээлэл олдсонгүй: {e}"}, status_code=502)

@app.get("/api/time")
def local_time(lat: float, lon: float):
    try:
        r = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={"latitude": lat, "longitude": lon, "current": "temperature_2m", "timezone": "auto"},
            timeout=8,
            headers=HEADERS,
        )
        r.raise_for_status()
        d = r.json()
        cur = d.get("current") or {}
        return {
            "ok": True,
            "timezone": d.get("timezone"),
            "time": cur.get("time"),
            "temperature_c": cur.get("temperature_2m"),
        }
    except Exception as e:
        return JSONResponse({"ok": False, "error": f"Цаг авч чадсангүй: {e}"}, status_code=502)

def query_overpass(lat: float, lon: float, radius: int):
    query = f"""
    [out:json][timeout:12];
    (
      node["highway"="bus_stop"](around:{radius},{lat},{lon});
      node["railway"="station"](around:{radius},{lat},{lon});
      node["railway"="halt"](around:{radius},{lat},{lon});
      node["railway"="tram_stop"](around:{radius},{lat},{lon});
      node["station"="subway"](around:{radius},{lat},{lon});
      way["railway"="station"](around:{radius},{lat},{lon});
    );
    out center 50;
    """
    r = requests.post("https://overpass-api.de/api/interpreter", data={"data": query}, timeout=15, headers=HEADERS)
    r.raise_for_status()
    elements = r.json().get("elements", [])
    items = []
    for el in elements:
        tags = el.get("tags") or {}
        elat = el.get("lat") or (el.get("center") or {}).get("lat")
        elon = el.get("lon") or (el.get("center") or {}).get("lon")
        if elat is None or elon is None:
            continue
        is_rail = bool(tags.get("railway") or tags.get("station") == "subway")
        kind = "Галт тэрэг / Метро" if is_rail else "Автобусны буудал"
        name = tags.get("name:mn") or tags.get("name") or "Нэргүй буудал"
        dist = haversine_m(lat, lon, float(elat), float(elon))
        items.append({
            "name": name,
            "type": kind,
            "distance_m": dist,
            "distance_text": format_dist(dist),
        })
    items.sort(key=lambda x: x["distance_m"])
    return items

def query_nominatim_fallback(lat: float, lon: float, delta: float = 0.08):
    items = []
    for q, kind in (("bus stop", "Автобусны буудал"), ("train station", "Галт тэрэгний буудал")):
        try:
            r = requests.get(
                "https://nominatim.openstreetmap.org/search",
                params={
                    "q": q,
                    "format": "jsonv2",
                    "limit": 5,
                    "viewbox": f"{lon-delta},{lat+delta},{lon+delta},{lat-delta}",
                    "bounded": 1,
                    "accept-language": "mn,en",
                },
                headers=HEADERS,
                timeout=8,
            )
            r.raise_for_status()
            for d in r.json():
                elat, elon = float(d["lat"]), float(d["lon"])
                dist = haversine_m(lat, lon, elat, elon)
                name = (d.get("display_name") or kind).split(",")[0]
                items.append({
                    "name": name,
                    "type": kind,
                    "distance_m": dist,
                    "distance_text": format_dist(dist),
                })
        except Exception:
            continue
    items.sort(key=lambda x: x["distance_m"])
    return items

@app.get("/api/stations")
def nearby_stations(lat: float, lon: float):
    used_radius = 2500
    items = []
    try:
        for rad in (2500, 6000, 15000):
            used_radius = rad
            items = query_overpass(lat, lon, rad)
            if items:
                break
    except Exception:
        items = []

    if not items:
        items = query_nominatim_fallback(lat, lon, delta=0.12)
        used_radius = 15000

    return {
        "ok": True,
        "radius_m": used_radius,
        "radius_text": format_dist(used_radius),
        "count": len(items[:10]),
        "stations": items[:10],
    }

HTML_PAGE = """<!doctype html>
<html lang="mn">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>DELGERMURUN Rescue AI</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Baloo+2:wght@600;700&family=Nunito:wght@500;600;700&display=swap" rel="stylesheet" />
  <style>
    :root {
      --bg1: #fff5e4;
      --bg2: #dff3ff;
      --card: rgba(255, 255, 255, 0.92);
      --text: #182b49;
      --muted: #4e648b;
      --accent: #ff7b54;
      --accent-2: #2493a8;
      --border: #d5e6f5;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 22px;
      background: linear-gradient(160deg, var(--bg1) 0%, var(--bg2) 60%, #cfeaff 100%);
      color: var(--text);
      font-family: "Nunito", system-ui, sans-serif;
      position: relative;
      overflow-x: hidden;
    }
    .city-scene {
      position: fixed;
      inset: 0;
      width: 100%;
      height: 100%;
      pointer-events: none;
      z-index: 0;
      opacity: 0.42;
    }
    .box {
      position: relative;
      z-index: 1;
      width: 100%;
      max-width: 780px;
      background: var(--card);
      backdrop-filter: blur(8px);
      border: 2px solid var(--border);
      border-radius: 28px;
      padding: 28px;
      box-shadow: 0 22px 55px rgba(24, 43, 73, 0.14);
    }
    .top { display: flex; align-items: center; gap: 14px; margin-bottom: 14px; }
    .avatar {
      width: 64px; height: 64px; flex: 0 0 auto; border-radius: 20px;
      background: #fff0d6; border: 2px solid #ffd38a; display: flex; align-items: center; justify-content: center;
    }
    h1 { margin: 0; font-family: "Baloo 2", cursive, sans-serif; font-size: 31px; color: #16324f; line-height: 1.1; }
    .notice {
      background: #fff7eb;
      border: 1.5px solid #ffb38a;
      color: #4f2c16;
      border-radius: 18px;
      padding: 15px 18px;
      font-size: 14.5px;
      line-height: 1.6;
      margin-bottom: 18px;
    }
    .notice p { margin: 0 0 8px; }
    .notice p:last-child { margin-bottom: 0; }
    .grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
    button.choice {
      appearance: none; border: 2px solid #cde0f5; background: #fff; color: var(--text);
      border-radius: 18px; padding: 15px 16px; font-family: "Nunito", sans-serif;
      font-size: 15px; font-weight: 700; text-align: left; cursor: pointer;
      transition: transform 0.12s ease, border-color 0.12s ease, background 0.12s ease;
    }
    button.choice:hover { transform: translateY(-2px); border-color: var(--accent); background: #fffaf5; }
    button.choice.active { border-color: var(--accent); background: #fff3ea; box-shadow: 0 0 0 3px rgba(255,123,84,0.16); }
    .panel {
      display: none; margin-top: 18px; background: #f5faff; border: 2px solid #d6e7f7;
      border-radius: 18px; padding: 18px; line-height: 1.68; font-size: 15px;
    }
    .panel.show { display: block; }
    .station-list { margin: 10px 0 0; padding-left: 18px; }
    .station-list li { margin-bottom: 7px; }
    .badge {
      display: inline-block; background: #e6f5f8; color: #196e7f; font-weight: 700;
      font-size: 12.5px; padding: 2px 8px; border-radius: 999px; margin-left: 6px;
    }
    .links { margin-top: 12px; display: flex; flex-wrap: wrap; gap: 10px; }
    .links a {
      text-decoration: none; background: var(--accent-2); color: #fff;
      font-weight: 700; font-size: 14px; padding: 9px 14px; border-radius: 12px;
    }
    @media (max-width: 620px) { .grid { grid-template-columns: 1fr; } }
  </style>
</head>
<body>
  <svg class="city-scene" viewBox="0 0 1440 900" preserveAspectRatio="xMidYMax slice" aria-hidden="true">
    <circle cx="1180" cy="140" r="85" fill="#ffe18d" opacity="0.7" />
    <rect x="40" y="380" width="110" height="520" rx="8" fill="#9bc2df" />
    <rect x="170" y="290" width="130" height="610" rx="8" fill="#82b0d4" />
    <rect x="320" y="430" width="105" height="470" rx="8" fill="#a7cae4" />
    <rect x="450" y="240" width="145" height="660" rx="10" fill="#77a7cd" />
    <rect x="625" y="360" width="120" height="540" rx="8" fill="#9bc2df" />
    <rect x="780" y="270" width="150" height="630" rx="10" fill="#82b0d4" />
    <rect x="960" y="400" width="120" height="500" rx="8" fill="#a7cae4" />
    <rect x="1110" y="220" width="160" height="680" rx="10" fill="#77a7cd" />
    <rect x="1295" y="350" width="110" height="550" rx="8" fill="#9bc2df" />
    <g fill="#fff8dc" opacity="0.75">
      <rect x="195" y="330" width="22" height="32" rx="3" />
      <rect x="235" y="330" width="22" height="32" rx="3" />
      <rect x="485" y="290" width="26" height="36" rx="3" />
      <rect x="532" y="290" width="26" height="36" rx="3" />
      <rect x="815" y="320" width="26" height="36" rx="3" />
      <rect x="862" y="320" width="26" height="36" rx="3" />
      <rect x="1148" y="275" width="28" height="38" rx="3" />
      <rect x="1198" y="275" width="28" height="38" rx="3" />
    </g>
    <rect x="0" y="760" width="1440" height="140" fill="#4f647d" />
    <line x1="0" y1="825" x2="1440" y2="825" stroke="#ffe58f" stroke-width="6" stroke-dasharray="36 28" />
    <g transform="translate(1070, 560)">
      <ellipse cx="75" cy="245" rx="52" ry="12" fill="#29384a" opacity="0.35" />
      <rect x="52" y="145" width="18" height="95" rx="9" fill="#2d4c73" />
      <rect x="82" y="145" width="18" height="95" rx="9" fill="#2d4c73" />
      <rect x="44" y="78" width="64" height="82" rx="22" fill="#ff7b54" />
      <circle cx="76" cy="48" r="26" fill="#ffd6b8" />
      <path d="M52 44 Q76 16 100 44" fill="#28384e" />
      <rect x="92" y="96" width="38" height="14" rx="7" fill="#ffd6b8" transform="rotate(-18 92 96)" />
      <rect x="122" y="72" width="22" height="36" rx="5" fill="#182b49" />
      <rect x="125" y="76" width="16" height="26" rx="3" fill="#6be3ff" />
    </g>
  </svg>

  <div class="box">
    <div class="top">
      <div class="avatar" aria-hidden="true">
        <svg width="46" height="46" viewBox="0 0 200 200">
          <circle cx="100" cy="106" r="72" fill="#ffd166" />
          <circle cx="74" cy="92" r="10" fill="#1b2a4a" />
          <circle cx="126" cy="92" r="10" fill="#1b2a4a" />
          <circle cx="77" cy="88" r="3.5" fill="#fff" />
          <circle cx="129" cy="88" r="3.5" fill="#fff" />
          <path d="M72 126 Q100 150 128 126" stroke="#ff7b54" stroke-width="9" fill="none" stroke-linecap="round" />
          <circle cx="56" cy="116" r="9" fill="#ff9ebb" opacity="0.7" />
          <circle cx="144" cy="116" r="9" fill="#ff9ebb" opacity="0.7" />
        </svg>
      </div>
      <div>
        <h1>DELGERMURUN Rescue AI</h1>
        <div style="color: var(--muted); font-size: 14px; font-weight: 600;">Байршил тогтоогч буюу аюулгүй байдлын туслах</div>
      </div>
    </div>

    <div class="notice">
      <p><strong>Та төөрсөн ч ганцаараа биш!</strong></p>
      <p>Байршлаа тодорхойлуулж, зөв замаа олоорой.</p>
      <p>📍 Төхөөрөмжийнхөө GPS-ийг асаана уу. Ингэснээр бид таны байршлыг тодорхойлж, танд туслах боломжтой болно.</p>
      <p><strong>Таны аюулгүй байдал бидний нэн тэргүүний зорилго.</strong></p>
    </div>

    <div class="grid">
      <button type="button" class="choice" onclick="runAction(this, 'loc')">1. Миний байршлыг тодорхойл</button>
      <button type="button" class="choice" onclick="runAction(this, 'time')">2. Цаг хэд болж байна вэ?</button>
      <button type="button" class="choice" onclick="runAction(this, 'transit')">3. Ойролцоох автобус / галт тэрэгний буудал</button>
      <button type="button" class="choice" onclick="runAction(this, 'sos')">4. Яаралтай тусламжийн утас (Монгол &amp; Гадаад)</button>
    </div>

    <div class="panel" id="out"></div>
    <div class="links" id="links"></div>
  </div>

  <script>
    const out = document.getElementById("out");
    const links = document.getElementById("links");
    const buttons = Array.from(document.querySelectorAll("button.choice"));
    let cachedLoc = null;
    let cachedAddr = null;

    function setActive(btn) {
      buttons.forEach(b => b.classList.toggle("active", b === btn));
      out.classList.add("show");
      links.innerHTML = "";
    }

    function getBrowserGeo() {
      return new Promise((resolve) => {
        if (!navigator.geolocation) return resolve(null);
        navigator.geolocation.getCurrentPosition(
          (pos) => resolve({
            source: "GPS/Хөтөч",
            lat: pos.coords.latitude,
            lon: pos.coords.longitude,
            accuracy: Math.round(pos.coords.accuracy),
            city: "",
            country: ""
          }),
          () => resolve(null),
          { enableHighAccuracy: true, timeout: 6000, maximumAge: 30000 }
        );
      });
    }

    async function resolveLocation() {
      if (cachedLoc) return cachedLoc;
      const gps = await getBrowserGeo();
      if (gps) {
        cachedLoc = gps;
        return gps;
      }
      const res = await fetch("/api/ip-location");
      const data = await res.json();
      if (data.ok) {
        cachedLoc = {
          source: "IP (нөөц)",
          lat: data.lat,
          lon: data.lon,
          accuracy: null,
          city: data.city,
          country: data.country
        };
        return cachedLoc;
      }
      throw new Error(data.error || "Байршил олдсонгүй.");
    }

    async function resolveAddress(loc) {
      if (cachedAddr) return cachedAddr;
      try {
        const res = await fetch(`/api/reverse-geocode?lat=${loc.lat}&lon=${loc.lon}`);
        const d = await res.json();
        if (d.ok) {
          cachedAddr = d;
          return d;
        }
      } catch {}
      return { country: loc.country || "", region: "", city: loc.city || "", district: "", khoroo: "" };
    }

    async function runAction(btn, mode) {
      setActive(btn);

      if (mode === "sos") {
        out.innerHTML =
          "<strong>ЯАРАЛТАЙ ТУСЛАМЖИЙН УТАС</strong><br><br>" +
          "<strong>Монгол Улс:</strong><br>• Онцгой байдал: 105<br>• Түргэн тусламж: 103<br>• Цагдаа: 102<br><br>" +
          "<strong>Гадаад улсууд:</strong><br>• Нэгдсэн (Европ / олон улс): 112<br>• АНУ / Канад: 911<br>• Их Британи: 999<br>• Япон: 110 / 119<br>• Өмнөд Солонгос: 112 / 119";
        return;
      }

      out.textContent = "Байршил болон бодит мэдээллийг татаж байна...";
      let loc;
      try {
        loc = await resolveLocation();
      } catch (e) {
        out.textContent = "Байршил тодорхойлж чадсангүй: " + e.message;
        return;
      }

      const addr = await resolveAddress(loc);
      const lat = loc.lat.toFixed(6);
      const lon = loc.lon.toFixed(6);
      const districtText = addr.district || "Тодорхойгүй";
      const khorooText = addr.khoroo || "Тодорхойгүй";
      const placeParts = [addr.country, addr.region, addr.city, addr.district, addr.khoroo].filter(Boolean);
      const placeText = placeParts.length ? placeParts.join(" / ") : "Тодорхойгүй";
      const accText = loc.accuracy ? ` (±${loc.accuracy} м)` : "";

      if (mode === "loc") {
        out.innerHTML =
          `<strong>Таны одоогийн байршил (${loc.source}):</strong><br>` +
          `• Дүүрэг: <strong>${districtText}</strong><br>` +
          `• Хороо: <strong>${khorooText}</strong><br>` +
          `• Бүрэн хаяг: ${placeText}<br>` +
          `• Өргөрөг: ${lat}<br>` +
          `• Уртраг: ${lon}${accText}`;
        links.innerHTML =
          `<a target="_blank" rel="noopener" href="https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=16/${lat}/${lon}">OpenStreetMap</a>` +
          `<a target="_blank" rel="noopener" href="https://www.google.com/maps?q=${lat},${lon}">Google Maps</a>`;
        return;
      }

      if (mode === "time") {
        const res = await fetch(`/api/time?lat=${loc.lat}&lon=${loc.lon}`);
        const t = await res.json();
        if (!t.ok) {
          out.textContent = t.error;
          return;
        }
        out.innerHTML =
          `<strong>Таны байршлын орон нутгийн цаг:</strong><br>` +
          `• Байршил: ${placeText}<br>` +
          `• Координат: ${lat}, ${lon}<br>` +
          `• Цагийн бүс: ${t.timezone}<br>` +
          `• Одоогийн цаг: <strong>${t.time}</strong>` +
          (t.temperature_c !== undefined && t.temperature_c !== null ? `<br>• Гаднах температур: ${t.temperature_c}°C` : "");
        return;
      }

      if (mode === "transit") {
        const res = await fetch(`/api/stations?lat=${loc.lat}&lon=${loc.lon}`);
        const s = await res.json();
        if (!s.ok) {
          out.textContent = s.error;
          return;
        }
        if (!s.stations || s.stations.length === 0) {
          out.innerHTML =
            `<strong>${placeText}</strong> (${lat}, ${lon}) орчимд буудлын мэдээлэл олдсонгүй. Доорх газрын зургаар шалгана уу.`;
        } else {
          const lis = s.stations.map(st =>
            `<li><strong>${st.name}</strong> <span class="badge">${st.distance_text} зайд</span> — ${st.type}</li>`
          ).join("");
          out.innerHTML =
            `<strong>Ойролцоох буудлууд (${s.radius_text} радиуст, ${placeText}):</strong>` +
            `<ul class="station-list">${lis}</ul>`;
        }
        links.innerHTML =
          `<a target="_blank" rel="noopener" href="https://www.google.com/maps/search/bus+station/@${lat},${lon},15z">Автобусны буудал (Maps)</a>` +
          `<a target="_blank" rel="noopener" href="https://www.google.com/maps/search/train+station/@${lat},${lon},15z">Галт тэрэгний буудал (Maps)</a>`;
      }
    }
  </script>
</body>
</html>
"""

@app.get("/", response_class=HTMLResponse)
def index():
    return HTML_PAGE

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("gps_rescue_app:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
