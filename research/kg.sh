#!/usr/bin/env bash
# Kaggle CLI with the token read from a local file at call time (never stored in the repository).
# usage: HIMSAT_KAGGLE_TOKEN_FILE=... research/kg.sh kernels status user/name
export KAGGLE_API_TOKEN="$(tr -d '\r\n ' < "${HIMSAT_KAGGLE_TOKEN_FILE:?set the token file path}")"
exec "$@"
