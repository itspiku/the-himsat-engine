#!/usr/bin/env bash
# Cache every study area's images, one area after another. Safe to stop and restart.
# The slip sums are made from the cache by fixed_sums.py.
export PYTHONPATH=.
run() {  # the catalogue has outages: wait and try again, for up to a day
  for i in $(seq 1 96); do
    .venv/Scripts/python.exe research/slip_sums.py --io 16 --cache-only "$@" && return
    echo "RETRY $2 in 15 min ($i)"; sleep 900
  done
  echo "FAILED $2"
}
# run --name khumbu --bbox 86.75 27.85 87.00 28.03 --start 2020 --pols VV        # control, no known collapse
run --name chamoli --bbox 79.62 30.28 79.84 30.48 --start 2017 --end 2021 --pols VV      # 7 Feb 2021
run --name blatten --bbox 7.76 46.34 7.92 46.46 --start 2020 --end 2025 --pols VV    # 28 May 2025
run --name scerscen --bbox 9.83 46.32 9.97 46.42 --start 2020 --end 2024 --pols VV   # 14 Apr 2024
run --name brienz --bbox 9.54 46.63 9.66 46.71 --start 2020 --end 2023 --pols VV     # 15 Jun 2023
run --name lhende --bbox 85.38 28.16 85.66 28.38 --start 2020 --pols VV VH     # Rasuwa / Langtang Lirung 2026
echo "ALL AREAS DONE"
