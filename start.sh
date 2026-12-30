#!/usr/bin/env bash
# Ubuntu 24.04 entry point (kept as a stable name for supervisor/systemd).
exec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/start_ubuntu2404.sh"
