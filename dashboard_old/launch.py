#!/usr/bin/env python3
"""
R¹E Dashboard launcher.
Run from r1e_scanner/ directory:
  python3 dashboard/launch.py
Then open: http://localhost:5000
"""

import subprocess
import sys
import webbrowser
from pathlib import Path
from time import sleep

def main():
    print("\n" + "="*50)
    print("  R¹E Research Platform")
    print("  Starting dashboard on http://localhost:5000")
    print("="*50 + "\n")

    app_path = Path(__file__).parent / "app.py"

    try:
        proc = subprocess.Popen(
            [sys.executable, str(app_path)],
            cwd=str(Path(__file__).parent.parent),
        )
        sleep(1.5)
        try:
            webbrowser.open("http://localhost:5000")
        except Exception:
            pass
        print("Dashboard running. Press Ctrl+C to stop.\n")
        proc.wait()
    except KeyboardInterrupt:
        print("\nDashboard stopped.")
        proc.terminate()

if __name__ == "__main__":
    main()
