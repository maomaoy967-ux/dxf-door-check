#!/usr/bin/env python3
"""Convenience entry point: python check_dxf.py check --input ... --output ..."""
from dxf_door_check.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
