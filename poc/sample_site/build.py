"""Builds services.html from data/services.json.

Run it directly (python build.py) or through run_checks.py, which builds before testing.
services.html is generated, so it is git-ignored; edit the data or this script instead.
"""

import html
import json
from pathlib import Path

from pricing import format_inr, member_price, price_with_gst

SITE = Path(__file__).resolve().parent

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Services and prices - ITMC Demo Clinic</title>
  <link rel="stylesheet" href="style.css">
</head>
<body>
  <header>
    <h1>ITMC Demo Clinic</h1>
    <nav>
      <a href="index.html">Home</a>
      <a href="about.html">About</a>
      <a href="services.html">Services</a>
    </nav>
  </header>

  <main>
    <section>
      <h2>Services and prices</h2>
      <p>All prices include {gst}% GST. Members get {discount}% off the base price.</p>
      <table>
        <thead>
          <tr><th>Service</th><th>Price</th><th>Member price</th></tr>
        </thead>
        <tbody>
{rows}
        </tbody>
      </table>
    </section>
  </main>
</body>
</html>
"""


def render(data: dict) -> str:
    gst, discount = data["gst_percent"], data["member_discount_percent"]
    rows = []
    for service in data["services"]:
        if not service.get("active"):
            continue
        rows.append(
            f"          <tr><td>{html.escape(service['name'])}</td>"
            f"<td>{format_inr(price_with_gst(service['price'], gst))}</td>"
            f"<td>{format_inr(member_price(service['price'], gst, discount))}</td></tr>"
        )
    return PAGE.format(gst=gst, discount=discount, rows="\n".join(rows))


def main() -> Path:
    data = json.loads((SITE / "data" / "services.json").read_text(encoding="utf-8"))
    out = SITE / "services.html"
    out.write_text(render(data), encoding="utf-8")
    return out


if __name__ == "__main__":
    print(f"Wrote {main()}")
