"""
Simple NASDAQ Biotech Ticker Fetcher
"""

import requests
import pandas as pd

print("Fetching biotech tickers from NASDAQ...")

url = "https://api.nasdaq.com/api/screener/stocks"
params = {
    "exchange": "NASDAQ",
    "limit": 200,
    "industry": "Biotechnology,Pharmaceuticals"
}

headers = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json"
}

try:
    resp = requests.get(url, headers=headers, params=params, timeout=30)
    print(f"Status: {resp.status_code}")
    
    if resp.status_code == 200:
        data = resp.json()
        rows = data.get("data", {}).get("rows", [])
        print(f"Found {len(rows)} companies")
        
        # Extract tickers
        tickers = []
        for row in rows[:20]:  # First 20 as sample
            ticker = row.get("symbol")
            name = row.get("name")
            industry = row.get("industry")
            print(f"  {ticker}: {name} ({industry})")
            tickers.append(ticker)
        
        print(f"\n✓ Total biotech tickers found: {len(rows)}")
    else:
        print(f"API returned: {resp.status_code}")
        print(resp.text[:200])
        
except Exception as e:
    print(f"Error: {e}")
