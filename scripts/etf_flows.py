#!/usr/bin/env python3
"""Fetch US spot Bitcoin, Ether or Solana ETF flows and print them as compact JSON.

Reads SoSoValue. If SoSoValue refuses the request (it blocks some networks), falls back to
CoinMarketCap, which has the last 90 days of daily net flows and each fund's net assets, but no
per-fund flows or coins held. The `src` field says which one answered.

Usage: etf_flows.py [btc|eth|sol]   (default btc)

The output shape is what liquidations.html reads (the `etf/btc`, `etf/eth` or `etf/sol` document on the hosted page):
  {asOf, updatedAt, tot: {a, f, c, v, h}, history: [{d, f, c, a, v}], funds: [{t, i, f, a, c, p}]}
"""
import json, sys, time, urllib.request
from datetime import datetime, timezone

API = "https://api.sosovalue.xyz/openapi/v2/etf/"
CMC = "https://api.coinmarketcap.com/data-api/v3/etf/"
UA = {"user-agent": "Mozilla/5.0 (etf-flows/1.0)"}


def post(path, asset):
    req = urllib.request.Request(API + path, data=json.dumps({"type": f"us-{asset}-spot"}).encode(),
                                 headers={"content-type": "application/json", **UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        body = json.load(r)
    if body.get("code") != 0:
        raise SystemExit(f"SoSoValue error on {path}: {body.get('msg')}")
    return body["data"]


def num(x):
    v = x.get("value") if isinstance(x, dict) else x
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return None


def cmc(path):
    with urllib.request.urlopen(urllib.request.Request(CMC + path, headers=UA), timeout=20) as r:
        body = json.load(r)
    if "data" not in body:
        raise SystemExit(f"CoinMarketCap error on {path}: {body.get('status')}")
    return body["data"]


def from_cmc(asset):
    day = lambda p: datetime.fromtimestamp(int(p["timestamp"]) / 1000, timezone.utc).strftime("%Y-%m-%d")
    daily = sorted(((day(p), float(p["value"])) for p in cmc(f"overview/netflow/chart?category={asset}&range=90d")["points"]))
    monthly = {day(p)[:7]: float(p["value"]) for p in cmc(f"overview/netflow/chart?category={asset}&range=all")["points"]}
    funds = cmc(f"list?category={asset}")
    if not daily:
        raise SystemExit("CoinMarketCap returned no flows")
    # The daily series only goes back 90 days; the monthly totals before it give the starting
    # point for the cumulative net inflow since launch.
    first_month = daily[0][0][:7]
    cum = sum(v for m, v in monthly.items() if m < first_month)
    cum += monthly.get(first_month, 0) - sum(v for d, v in daily if d[:7] == first_month)
    history = []
    for d, v in daily:
        cum += v
        history.append({"d": d, "f": round(v, 2), "c": round(cum, 2), "a": None, "v": None})
    live = [f for f in funds if f.get("type") == "Spot" and f.get("country") == "us" and f.get("status") == "open" and f.get("aum")]
    aum = round(sum(float(f["aum"]) for f in live), 2) or None
    history[-1]["a"] = aum
    return {
        "src": "CoinMarketCap",
        "asOf": history[-1]["d"],
        "updatedAt": int(time.time() * 1000),
        "tot": {"a": aum, "f": history[-1]["f"], "c": history[-1]["c"],
                "v": round(sum(float(f.get("volume") or 0) for f in live), 2) or None, "h": None},
        "history": history,
        "funds": [{"t": f["ticker"], "i": (f.get("name") or "").strip(), "f": None, "a": num(f["aum"]),
                   "c": None, "p": num(f.get("premiumDiscount"))} for f in live],
    }


def main():
    asset = (sys.argv[1] if len(sys.argv) > 1 else "btc").lower()
    if asset not in ("btc", "eth", "sol"):
        raise SystemExit("asset must be btc, eth or sol")
    try:
        out = from_sosovalue(asset)
    except (OSError, ValueError, KeyError, SystemExit) as e:
        print(f"SoSoValue failed ({e}), using CoinMarketCap", file=sys.stderr)
        out = from_cmc(asset)
    json.dump(out, sys.stdout, separators=(",", ":"))


def from_sosovalue(asset):
    hist = post("historicalInflowChart", asset)
    cur = post("currentEtfDataMetrics", asset)
    history = sorted(({"d": r["date"], "f": num(r.get("totalNetInflow")), "c": num(r.get("cumNetInflow")),
                       "a": num(r.get("totalNetAssets")), "v": num(r.get("totalValueTraded"))} for r in hist),
                     key=lambda r: r["d"])
    funds = [{"t": e["ticker"], "i": (e.get("institute") or "").strip(), "f": num(e.get("dailyNetInflow")),
              "a": num(e.get("netAssets")), "c": num(e.get("cumNetInflow")),
              "p": num(e.get("discountPremiumRate"))} for e in cur.get("list", [])]
    return {
        "src": "SoSoValue",
        "asOf": cur["dailyNetInflow"]["lastUpdateDate"],
        "updatedAt": int(time.time() * 1000),
        "tot": {"a": num(cur["totalNetAssets"]), "f": num(cur["dailyNetInflow"]), "c": num(cur["cumNetInflow"]),
                "v": num(cur["dailyTotalValueTraded"]), "h": num(cur["totalTokenHoldings"])},
        "history": history,
        "funds": funds,
    }


if __name__ == "__main__":
    main()
