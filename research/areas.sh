#!/usr/bin/env bash
# Build slip sums for every study area, one after another. Safe to stop and restart: images are cached.
export PYTHONPATH=.
run() { .venv/Scripts/python.exe research/slip_sums.py --io 16 --cpu "${CPU:-3}" "$@" || echo "FAILED $2"; }
run --name lhende --bbox 85.38 28.16 85.66 28.38 --start 2018 --pols VV        # Rasuwa / Langtang Lirung 2026
cp data/research/lhende/meta.json data/research/lhende/meta_vv.json
run --name lhende --bbox 85.38 28.16 85.66 28.38 --start 2018 --pols VV VH
run --name chamoli --bbox 79.62 30.28 79.84 30.48 --start 2017 --end 2021      # 7 Feb 2021
run --name khumbu --bbox 86.75 27.85 87.00 28.03 --start 2018 --pols VV        # control, no known collapse
run --name blatten --bbox 7.76 46.34 7.92 46.46 --start 2019 --end 2025 --pols VV    # 28 May 2025
run --name scerscen --bbox 9.83 46.32 9.97 46.42 --start 2019 --end 2024 --pols VV   # 14 Apr 2024
run --name brienz --bbox 9.54 46.63 9.66 46.71 --start 2019 --end 2023 --pols VV     # 15 Jun 2023
echo "ALL AREAS DONE"
