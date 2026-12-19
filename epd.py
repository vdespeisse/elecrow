#!/usr/bin/env python3
"""Backwards-compatible entry point: same as the `eink` command. See eink/cli.py."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from eink.cli import main  # noqa: E402

if __name__ == "__main__":
    main()
