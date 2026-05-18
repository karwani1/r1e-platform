"""
Fixed ClinicalTrials.gov API caller
"""

import requests
import pandas as pd
import time
import logging

log = logging.getLogger("r1e.clinicaltrials")

HEADERS = {"User-Agent": "R1E Research Scanner research@r1efund.com"}

def fetch_clinical_trials():
    """Fetch clinical trials using simpler API call"""
    url = "https://clinicaltrials.gov/api/v2/studies"
    params = {
        "query.term": "AREA[Phase]PHASE2 OR AREA[Phase]PHASE3",
        "filter.overallStatus": "RECRUITING,ACTIVE_NOT_RECRUITING",
        "pageSize": "100",
        "format": "json"
    }
    
    all_trials = []
    page_token = None
    
    while True:
        if page_token:
            params["pageToken"] = page_token
        
        try:
            resp = requests.get(url, params=params, headers=HEADERS, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            
            studies = data.get("studies", [])
            all_trials.extend(studies)
            
            log.info(f"Fetched {len(studies)} trials, total: {len(all_trials)}")
            
            page_token = data.get("nextPageToken")
            if not page_token:
                break
                
            time.sleep(1)
        except Exception as e:
            log.error(f"API error: {e}")
            break
    
    return all_trials
