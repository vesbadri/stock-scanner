#!/usr/bin/env python3
"""
India stock news scanner (research assistant, NOT investment advice).

Pipeline:  RSS news -> tag companies -> score headlines -> add price trend -> ranked report

Usage:
  python3 stock_news_scanner.py --demo              # offline test with sample headlines
  python3 stock_news_scanner.py                     # live RSS feeds, keyword scoring
  python3 stock_news_scanner.py --prices            # also fetch price trend (Yahoo Finance)
  ANTHROPIC_API_KEY=sk-... python3 stock_news_scanner.py --llm --prices
                                                    # LLM-based headline scoring (better than keywords)

Only the Python standard library is needed.
"""
import argparse, json, math, os, re, sys, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

FEEDS = {
    "Economic Times Markets": "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
    "ET Stocks": "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms",
    "Moneycontrol": "https://www.moneycontrol.com/rss/marketreports.xml",
    "Moneycontrol Business": "https://www.moneycontrol.com/rss/business.xml",
    "Business Standard Markets": "https://www.business-standard.com/rss/markets-106.rss",
    "Mint Markets": "https://www.livemint.com/rss/markets",
}

# Extend freely: ticker (NSE symbol) -> aliases used in headlines
COMPANIES = {
    "RELIANCE": ["Reliance Industries", "Reliance", "RIL"],
    "TCS": ["TCS", "Tata Consultancy"],
    "INFY": ["Infosys"],
    "HDFCBANK": ["HDFC Bank"],
    "ICICIBANK": ["ICICI Bank"],
    "SBIN": ["SBI", "State Bank of India"],
    "AXISBANK": ["Axis Bank"],
    "KOTAKBANK": ["Kotak Mahindra Bank", "Kotak Bank"],
    "BHARTIARTL": ["Bharti Airtel", "Airtel"],
    "ITC": ["ITC"],
    "LT": ["Larsen & Toubro", "L&T"],
    "HINDUNILVR": ["Hindustan Unilever", "HUL"],
    "MARUTI": ["Maruti Suzuki", "Maruti"],
    "M&M": ["Mahindra & Mahindra", "M&M"],
    "TATAMOTORS": ["Tata Motors"],
    "TATASTEEL": ["Tata Steel"],
    "SUNPHARMA": ["Sun Pharma"],
    "DRREDDY": ["Dr Reddy's", "Dr Reddys"],
    "CIPLA": ["Cipla"],
    "WIPRO": ["Wipro"],
    "HCLTECH": ["HCLTech", "HCL Tech"],
    "TECHM": ["Tech Mahindra"],
    "BAJFINANCE": ["Bajaj Finance"],
    "ADANIENT": ["Adani Enterprises"],
    "ADANIPORTS": ["Adani Ports"],
    "NTPC": ["NTPC"],
    "POWERGRID": ["Power Grid", "PowerGrid"],
    "ONGC": ["ONGC"],
    "COALINDIA": ["Coal India"],
    "ULTRACEMCO": ["UltraTech Cement", "UltraTech"],
    "TITAN": ["Titan"],
    "ASIANPAINT": ["Asian Paints"],
    "NESTLEIND": ["Nestle India"],
    "JSWSTEEL": ["JSW Steel"],
    "HINDALCO": ["Hindalco"],
    "BEL": ["Bharat Electronics", "BEL"],
    "HAL": ["Hindustan Aeronautics", "HAL"],
    "ZOMATO": ["Zomato", "Eternal"],
    "IRCTC": ["IRCTC"],
    "DLF": ["DLF"],
    "TRENT": ["Trent"],
}

POS = {  # phrase: weight
    "order win": 2, "bags order": 2, "wins order": 2, "secures order": 2, "big order": 2,
    "profit jumps": 2, "profit rises": 1.5, "profit surges": 2, "beats estimates": 2,
    "record profit": 2, "record high": 1, "net profit up": 1.5, "strong q": 1.5,
    "upgrade": 1.5, "upgrades": 1.5, "buy rating": 1.5, "target price raised": 1.5,
    "raises guidance": 2, "dividend": 0.5, "buyback": 1, "bonus": 0.5,
    "promoter buying": 1.5, "stake increase": 1, "acquisition": 0.5, "approval": 1,
    "expansion": 0.5, "capacity addition": 1, "debt reduction": 1, "margin expansion": 1.5,
    "block deal buy": 1, "fii buying": 1, "outperform": 1.5,
}
NEG = {
    "profit falls": -2, "profit drops": -2, "profit declines": -2, "misses estimates": -2,
    "net loss": -2, "loss widens": -2, "weak q": -1.5, "downgrade": -2, "downgrades": -2,
    "sell rating": -2, "target price cut": -1.5, "cuts guidance": -2, "probe": -2,
    "sebi notice": -2, "penalty": -1.5, "fraud": -3, "raid": -2, "default": -3,
    "promoter selling": -1.5, "pledge": -1, "resigns": -1, "plunges": -2, "slumps": -1.5,
    "tumbles": -1.5, "ban": -2, "recall": -1.5, "margin pressure": -1.5, "debt rises": -1,
    "underperform": -1.5, "fii selling": -1, "stake sale": -0.5, "downgraded": -2,
}

HEADERS = {"User-Agent": "Mozilla/5.0 (research scanner)"}


def http_get(url, timeout=15, headers=None):
    req = urllib.request.Request(url, headers=headers or HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def fetch_feeds():
    items = []
    for source, url in FEEDS.items():
        try:
            root = ET.fromstring(http_get(url))
        except Exception as e:
            print(f"  ! skipped {source}: {e}", file=sys.stderr)
            continue
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            link = (it.findtext("link") or "").strip()
            pub = it.findtext("pubDate")
            try:
                dt = parsedate_to_datetime(pub) if pub else datetime.now(timezone.utc)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
            except Exception:
                dt = datetime.now(timezone.utc)
            if title:
                items.append({"title": title, "link": link, "source": source, "date": dt})
    return items


def demo_items():
    now = datetime.now(timezone.utc)
    rows = [
        ("L&T bags order worth Rs 5,000 crore for metro project", "Demo"),
        ("Larsen & Toubro Q2 profit jumps 18%, beats estimates", "Demo"),
        ("Infosys raises guidance after strong Q2 deal wins", "Demo"),
        ("TCS gets upgrade from brokerage, target price raised", "Demo"),
        ("Tata Motors faces probe over emission norms, shares tumble", "Demo"),
        ("Reliance Industries profit falls on weak refining margins", "Demo"),
        ("HDFC Bank net profit up 12%, margin expansion seen", "Demo"),
        ("Zomato net loss widens as quick commerce costs rise", "Demo"),
        ("Bharat Electronics wins order from defence ministry", "Demo"),
        ("Sensex ends flat ahead of RBI policy", "Demo"),
    ]
    return [{"title": t, "link": "https://example.com/demo", "source": s,
             "date": now} for t, s in rows]


def tag_companies(title):
    found = []
    for ticker, aliases in COMPANIES.items():
        for a in aliases:
            pat = r"(?<![A-Za-z0-9])" + re.escape(a) + r"(?![A-Za-z0-9])"
            if re.search(pat, title, flags=re.I if len(a) > 4 else 0):
                found.append(ticker)
                break
    return found


def keyword_score(title):
    t = title.lower()
    s = 0.0
    for lex in (POS, NEG):
        for phrase, w in lex.items():
            if phrase in t:
                s += w
    return max(-3.0, min(3.0, s))


def llm_scores(items):
    """Score tagged headlines -3..+3 with Claude. Falls back to keywords on any error."""
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        print("  ! ANTHROPIC_API_KEY not set, using keyword scoring", file=sys.stderr)
        return
    for i in range(0, len(items), 25):
        batch = items[i:i + 25]
        listing = "\n".join(f"{n}. [{', '.join(b['tickers'])}] {b['title']}" for n, b in enumerate(batch))
        prompt = (
            "You are screening Indian stock-market headlines. For each numbered headline, rate the likely "
            "impact on the tagged company's share price over the next 1-3 months, from -3 (very negative) "
            "to +3 (very positive). Use 0 for noise or already-known/priced-in news. Be conservative.\n"
            'Reply with ONLY JSON: [{"i":0,"score":1.5}, ...]\n\n' + listing)
        body = json.dumps({"model": "claude-sonnet-5-5", "max_tokens": 1500,
                           "messages": [{"role": "user", "content": prompt}]}).encode()
        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages", data=body, method="POST",
            headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                     "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                text = json.load(r)["content"][0]["text"]
            arr = json.loads(text[text.index("["): text.rindex("]") + 1])
            for row in arr:
                batch[int(row["i"])]["score"] = max(-3.0, min(3.0, float(row["score"])))
        except Exception as e:
            print(f"  ! LLM scoring failed for a batch ({e}); keywords used there", file=sys.stderr)


def price_stats(ticker):
    """Trend stats from Yahoo Finance's public chart endpoint (NSE: .NS). Returns None on failure."""
    sym = ticker.replace("&", "%26") + ".NS"
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=6mo&interval=1d"
    try:
        d = json.loads(http_get(url))["chart"]["result"][0]
        q = d["indicators"]["quote"][0]
        pairs = [(c, v) for c, v in zip(q["close"], q["volume"]) if c is not None]
        closes = [c for c, _ in pairs]
        vols = [v or 0 for _, v in pairs]
        if len(closes) < 60:
            return None
        last = closes[-1]
        sma50 = sum(closes[-50:]) / 50
        return {
            "last": last,
            "ret_1m": last / closes[-22] - 1,
            "ret_3m": last / closes[-64] - 1 if len(closes) >= 64 else None,
            "above_sma50": last > sma50,
            "vol_ratio": (sum(vols[-5:]) / 5) / max(1, sum(vols[-20:]) / 20),
        }
    except Exception:
        return None


def tech_adjust(p):
    if not p:
        return 0.0, ""
    adj, notes = 0.0, []
    if p["above_sma50"]:
        adj += 1; notes.append("above 50-day avg")
    else:
        adj -= 1; notes.append("below 50-day avg")
    if p["ret_1m"] > 0.25:
        adj -= 1.5; notes.append("already up >25% in 1 month (stretched)")
    if p["vol_ratio"] > 1.5:
        notes.append("volume spike")
    return adj, "; ".join(notes)


def run(args):
    print("Fetching news..." if not args.demo else "Demo mode (sample headlines)...")
    items = demo_items() if args.demo else fetch_feeds()
    now = datetime.now(timezone.utc)
    items = [i for i in items if (now - i["date"]).total_seconds() <= args.days * 86400]

    tagged = []
    for it in items:
        tk = tag_companies(it["title"])
        if tk:
            it["tickers"] = tk
            it["score"] = keyword_score(it["title"])
            tagged.append(it)
    print(f"  {len(items)} headlines in window, {len(tagged)} mention tracked companies")

    if args.llm and tagged:
        llm_scores(tagged)

    agg = {}
    for it in tagged:
        age_days = (now - it["date"]).total_seconds() / 86400
        decay = math.exp(-age_days / 3.0)  # news fades with a ~3-day time constant
        for tk in it["tickers"]:
            a = agg.setdefault(tk, {"news": 0.0, "items": []})
            a["news"] += it["score"] * decay
            a["items"].append(it)

    rows = []
    for tk, a in agg.items():
        p = price_stats(tk) if args.prices and not args.demo else None
        adj, note = tech_adjust(p)
        rows.append({"ticker": tk, "news": a["news"], "adj": adj, "total": a["news"] + adj,
                     "note": note, "p": p, "items": sorted(a["items"], key=lambda x: -abs(x["score"]))})
    rows.sort(key=lambda r: -r["total"])
    return rows


def report(rows, top):
    out = [f"# India stock news scanner: {datetime.now().strftime('%d %b %Y %H:%M')}", "",
           "> Research aid only, not investment advice. News is already public and often priced in. "
           "Verify every item at the source, check fundamentals and valuation, and consult a "
           "SEBI-registered advisor before acting.", ""]
    pos = [r for r in rows if r["total"] > 0][:top]
    neg = [r for r in rows if r["total"] < 0][::-1][:5]

    def block(r):
        lines = [f"### {r['ticker']}: score {r['total']:+.1f} (news {r['news']:+.1f}, trend {r['adj']:+.1f})"]
        p = r["p"]
        if p:
            m3 = f", 3m {p['ret_3m']*100:+.0f}%" if p["ret_3m"] is not None else ""
            lines.append(f"- Price Rs {p['last']:.0f}: 1m {p['ret_1m']*100:+.0f}%{m3}; {r['note']}")
        for it in r["items"][:3]:
            lines.append(f"- ({it['score']:+.1f}) [{it['title']}]({it['link']}) _{it['source']}_")
        return "\n".join(lines)

    out.append("## Watchlist candidates (positive news flow)")
    out += [block(r) + "\n" for r in pos] or ["_None found._"]
    out.append("## Cautions (negative news flow)")
    out += [block(r) + "\n" for r in neg] or ["_None found._"]
    return "\n".join(out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--demo", action="store_true", help="use built-in sample headlines, no network")
    ap.add_argument("--llm", action="store_true", help="score headlines with Claude (needs ANTHROPIC_API_KEY)")
    ap.add_argument("--prices", action="store_true", help="add price-trend data from Yahoo Finance")
    ap.add_argument("--days", type=float, default=3, help="only use news from the last N days (default 3)")
    ap.add_argument("--top", type=int, default=10, help="max candidates to list")
    ap.add_argument("--out", default="scanner_report.md", help="markdown output file")
    a = ap.parse_args()
    md = report(run(a), a.top)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(md)
    print(md)
    print(f"\nSaved to {a.out}")
