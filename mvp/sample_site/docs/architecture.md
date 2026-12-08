# ITMC Demo Clinic site: architecture

A small static website for a vet clinic. It is the practice target for the AI SDLC dev
team, so it is deliberately simple. Keep this document current: the team's Architecture
agent updates it, through a pull request, when a change affects the structure below.

## Components

| Component | File | Role |
|---|---|---|
| Static pages | `index.html`, `about.html` | Hand-written HTML. Share one header, navigation and stylesheet |
| Stylesheet | `style.css` | All presentation |
| Service data | `data/services.json` | The single source of the clinic's services: name, base price in whole rupees, whether active. Also holds the GST rate and the member discount |
| Price rules | `pricing.py` | Pure functions: member price (discount, then GST, rounded half up), non-member price, and Indian digit grouping for rupees |
| Page generator | `build.py` | Reads the service data, applies the price rules, and writes `services.html` |
| Generated page | `services.html` | Output of `build.py`. Git-ignored; never edited by hand |
| Checks | `run_checks.py`, `tests/` | Build the site, run every test, then lint with CI's rules |

## How a price reaches the page

```
data/services.json ──► build.py ──► pricing.py (member_price, price_with_gst, format_inr)
                          │
                          ▼
                    services.html  (active services only)
```

## Rules that hold everywhere

- Prices are whole rupees; rounding happens once, at the end, half up.
- Inactive services stay in the data and are left off the page; they are never deleted.
- Pages are static files with no server and no JavaScript.
- Every visible behaviour has a test in `tests/`.

## Decisions

Recorded as ADRs in [`adr/`](adr/), one file each, numbered in order.
