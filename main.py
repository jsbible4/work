"""
진입점: uv run main.py
"""
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from proxy.server import main

if __name__ == "__main__":
    main()
