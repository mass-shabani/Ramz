"""
market_data — internal data layer for markets.

This package contains:
    interfaces.py  — BaseMarketProvider ABC (TASK 76.10)
    registry.py    — provider discovery from context.services (TASK 76.11)
    presence.py    — PresenceRegistry (TASK 76.12)
    aggregator.py  — multi-source merge + FX conversion (TASK 76.13)
    poller.py      — conditional background loop (TASK 76.14)

Not intended for direct import from outside markets.
External consumers use `markets_service` (market_service.api).
"""
