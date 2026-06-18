"""Ensure frontend root is on sys.path regardless of entry script location."""
import sys
from pathlib import Path

SITE_ROOT = Path(__file__).resolve().parent
if str(SITE_ROOT) not in sys.path:
    sys.path.insert(0, str(SITE_ROOT))
