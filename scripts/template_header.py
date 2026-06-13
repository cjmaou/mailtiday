#!/usr/bin/env python3
# ============================================================
# Script: {filename}
# Purpose: {description}
# ============================================================

import sys
print("\n" + "=" * 60)
with open(__file__) as f:
    print(''.join(f.readlines()[:5]), end='')
print("=" * 60 + "\n")
