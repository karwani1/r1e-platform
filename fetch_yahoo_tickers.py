"""
Fetch biotech tickers using Yahoo Finance
"""

import yfinance as yf
import pandas as pd
import requests
from bs4 import BeautifulSoup

def get_nasdaq_biotech_tickers():
    """Get biotech tickers from NASDAQ via Yahoo"""
    
    # Yahoo Finance sector/industry screener
    url = "https://finance.yahoo.com/screener/predefined/ms_biotechnology"
    
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
    }
    
    response = requests.get(url, headers=headers)
    
    # Parse tickers from page
    import re
    tickers = re.findall(r'<a href="/quote/([A-Z]+)"', response.text)
    tickers = list(dict.fromkeys(tickers))  # Remove duplicates
    
    return tickers[:200]  # First 200

def get_company_info(ticker):
    """Get company details"""
    try:
        stock = yf.Ticker(ticker)
        info = stock.info
        return {
            "Symbol": ticker,
            "Name": info.get("longName", info.get("shortName", "")),
            "Market Cap": info.get("marketCap", 0),
            "Sector": info.get("sector", ""),
            "Industry": info.get("industry", "")
        }
    except:
        return None

if __name__ == "__main__":
    print("Fetching biotech tickers...")
    tickers = get_nasdaq_biotech_tickers()
    print(f"Found {len(tickers)} tickers")
    
    companies = []
    for ticker in tickers[:50]:  # First 50 as test
        info = get_company_info(ticker)
        if info and info["Industry"] and "Biotech" in info["Industry"]:
            companies.append(info)
            print(f"  {ticker}: {info['Name'][:40]}")
    
    df = pd.DataFrame(companies)
    df.to_csv("data/yahoo_biotech.csv", index=False)
    print(f"\nSaved {len(df)} biotech companies")
