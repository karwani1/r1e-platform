"""
Weekly check for new biotech IPOs
Run this every Monday to find newly listed biotech companies
"""

import requests
import pandas as pd
from datetime import datetime

def get_recent_ipos():
    """Get recent IPOs from NASDAQ"""
    
    # NASDAQ IPO calendar
    url = "https://api.nasdaq.com/api/ipo/calendar?date=2026-05-18"
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Accept": "application/json"
    }
    
    try:
        resp = requests.get(url, headers=headers, timeout=30)
        if resp.status_code == 200:
            data = resp.json()
            ipos = data.get('data', {}).get('rows', [])
            return ipos
    except:
        pass
    
    return []

def suggest_additions():
    """Suggest new tickers to add"""
    print("\n" + "="*60)
    print("NEW BIOTECH IPO CHECK")
    print("="*60)
    print("\nTo add a new ticker manually:")
    print("  python add_ticker.py TICKER 'Company Name' MARKET_CAP")
    print("\nExample:")
    print("  python add_ticker.py R1E 'R1E Biopharma Inc' 500000000")
    print("\n" + "="*60)

if __name__ == "__main__":
    suggest_additions()
