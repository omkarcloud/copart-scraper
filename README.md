# 🚀 Copart Scraper

Copart Scraper is a **free and open-source** scraper that gets you **unlimited** detailed Copart data for free.

## ✨ What Can I Get?

- 🚗 **Full records of 400,000+ vehicles for sale** — masked VIN, odometer, title, damage, run & drive checks, current bid, photos, walk-around video, AutoCheck score & condition report
- 🔎 **Search 280K+ run & drive lots and 26K+ Buy It Now deals with 30+ filters** — make, model, year, odometer, damage, title type, sale date, current bid and miles from any ZIP
- 🔨 **500+ upcoming auctions at 229 yards** — every sale's day, start time and lots, plus the lots Copart shows as similar to any vehicle
- 📍 **244 Copart yards in 7 countries** — address, phone, opening hours, sale day, time zone and map coordinates

## 🚗 Example: A Full Copart Lot

```json
{
  "lot_number": 76493876,
  "link": "https://www.copart.com/lot/76493876/clean-title-2023-tesla-model-3-fl-miami-south",
  "title": "2023 TESLA MODEL 3",
  "vin_masked": "5YJ3E1EA9PF******",
  "body_style": "SEDAN",
  "fuel": "ELECTRIC",
  "has_keys": true,
  "odometer": { "reading": 31435, "unit": "mi", "status": "ACTUAL" },
  "title_document": { "state": "FL", "type": "CERTIFICATE OF TITLE", "group": "CLEAN TITLE" },
  "damage": { "primary": "FRONT END", "secondary": null },
  "condition": { "status": "RUNS AND DRIVES", "grade": 1.7, "is_engine_start_verified": true },
  "pricing": { "currency": "USD", "current_bid": 4200, "minimum_bid": 100 },
  "sale": { "status": "Minimum Bid", "date": "2026-12-08T17:00:00Z", "local_time": "12:00", "name": "WHOLESALE AUCTION" },
  "location": { "yard_name": "FL - MIAMI SOUTH", "city": "HOMESTEAD", "state": "FL", "zip": "33032-3801" },
  "history_report": { "provider": "AutoCheck", "score": 94, "owners_count": 2, "has_accident_reported": true },
  "condition_report": [
    { "item": "Left Head Lamp", "damage": "Missing", "severity": "Replacement Required", "area": "front left" }
  ],
  "photos": [{ "link": "https://cs.copart.com/v1/AUTH_svc.pdoc00001/ids-c-prod-lpp/1226/7e0da942ec084f28b215d1cd5b981948_ful.jpg" }],
  "videos": [{ "link": "https://cs.copart.com/v1/AUTH_svc.pdoc00001/ids-c-prod-lpp/1226/7b328fd00a7f44d9915d16d68a97c923_O.mp4" }]
}
```

*Trimmed for readability.*

## 🚀 Unlimited Free Copart Data — Get It in 60 Seconds

1️⃣ Clone and install:
```bash
git clone https://github.com/omkarcloud/copart-scraper
cd copart-scraper
python -m pip install -r requirements.txt
```

2️⃣ Start the API:
```bash
python run.py
```

No browser and no proxy needed: Copart's pages sit behind Imperva, and Copart Scraper reads the JSON calls those pages make, which answer plain HTTP from your own connection. Want a proxy anyway? Set `COPART_PROXY=http://user:pass@host:port`.

3️⃣ Get your first data:
```bash
curl "http://localhost:8000/lots/details?lot=76493876"
```

```json
{
  "lot_number": 76493876,
  "link": "https://www.copart.com/lot/76493876/clean-title-2023-tesla-model-3-fl-miami-south",
  "title": "2023 TESLA MODEL 3",
  "year": 2023,
  "make": "TESLA",
  "model": "MODEL 3",
  "vin_masked": "5YJ3E1EA9PF******",
  "color": "WHITE",
  "drive": "REAR WHEEL DRIVE",
  "fuel": "ELECTRIC",
  "odometer": { "reading": 31435, "unit": "mi", "status": "ACTUAL" },
  "title_document": { "state": "FL", "group": "CLEAN TITLE" },
  "damage": { "primary": "FRONT END", "secondary": null },
  "condition": { "status": "RUNS AND DRIVES", "grade": 1.7 },
  "pricing": { "currency": "USD", "current_bid": 4200 },
  "sale": { "status": "Minimum Bid", "date": "2026-12-08T17:00:00Z", "name": "WHOLESALE AUCTION" },
  "location": { "yard_name": "FL - MIAMI SOUTH", "city": "HOMESTEAD", "state": "FL" },
  "history_report": { "provider": "AutoCheck", "score": 94, "owners_count": 2 }
}
```

All 9 endpoints are now live at `http://localhost:8000`.

## 📚 Endpoints

9 endpoints cover everything you need.

| Endpoint | Path | Returns |
|---|---|---|
| Lot Details | `/lots/details` | A vehicle in full: specs, bids, photos, AutoCheck and condition report |
| Search Suggestions | `/lots/suggestions` | The makes and models Copart suggests as you type |
| Search Lots | `/lots/search` | 400K+ lots with 30+ filters, 100 per page |
| Similar Lots | `/lots/similar` | The lots Copart shows as similar to any lot |
| Auction Calendar / Auction Lots | `/auctions/list`, `/auctions/lots` | Every upcoming sale, and the lots of any sale, 100 per page |
| Search Filters | `/lots/filters` | Every filter of a search with its lot counts |
| Locations / Location Details | `/locations/list`, `/locations/details` | Every yard with address, phone, hours and sale day |

## 🔍 Exploring Parameters

The same API is published on RapidAPI, and its playground is the easiest place to try parameters and see raw responses. Once a request looks right, run it locally for **unlimited free** data.

1. [Subscribe to the free plan](https://rapidapi.com/OmkarCloud/api/best-copart-scraper-free-1000-calls/pricing) — 1,000 calls/month, no credit card.
2. [Try the endpoints in the playground](https://rapidapi.com/OmkarCloud/api/best-copart-scraper-free-1000-calls/playground) — every param is pre-filled, so you see real data in one click.
3. Copy the generated code and replace `https://best-copart-scraper-free-1000-calls.p.rapidapi.com` with `http://localhost:8000`. It will now run against your local API.

```python
import requests

# generated by the playground, host swapped for the local API
response = requests.get(
    "http://localhost:8000/lots/details",
    params={"lot": "76493876"},
)
print(response.json())
```

## 💬 Have Questions? We Have Answers.

You're a developer — we know how hard completing a project can be. So we offer full support: just message us and we'll reply ✅ with a solution within 1 working day.

[![Message Us on WhatsApp about Copart Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/whatsapp-us.png)](https://www.omkar.cloud/l/copart-scraper-github-whatsapp)

[![Ask Us by Email about Copart Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/ask-on-email.png)](mailto:happy.to.help@omkar.cloud?subject=Help%20with%20Copart%20Scraper%20API&body=I%20need%20help%20using%20the%20Copart%20Scraper%20API.)

## ⚡ Popular Scrapers by Omkar Cloud

- [**Google Maps Scraper (3,100+ GitHub Stars)**](https://github.com/omkarcloud/google-maps-scraper) — type "dentists in New York", get every business as a ready-to-call lead list: phones, emails, websites & reviews. Up to 100K free leads/month.
- [**G2 Scraper**](https://www.omkar.cloud/tools/g2-scraper) — G2 product details, ratings & AI-found contacts
- [**Website Email Contact Scraper**](https://www.omkar.cloud/tools/website-email-contact-scraper) — emails, phones & socials from any website
- [**AliExpress Scraper**](https://www.omkar.cloud/tools/aliexpress-scraper-api) — live product details, SKU variants, stock & shipping
- [**Booking Scraper**](https://www.omkar.cloud/tools/booking-scraper) — Booking.com hotels: prices, ratings, rooms & amenities
- [**Etsy Scraper**](https://www.omkar.cloud/tools/etsy-scraper) — Etsy products: prices, discounts, shops & variations

## ⭐ Love It? [Star It ⭐!](https://github.com/omkarcloud/copart-scraper)

Star the repo ⭐ and become my star hero!

It's just 1 click, but it means the world to me.

[![Star us on GitHub](https://raw.githubusercontent.com/omkarcloud/google-maps-scraper/master/screenshots/star-us.png)](https://github.com/omkarcloud/copart-scraper)
