"""Generators of the business and publication calendars (SPEC §4.7).

Each generator reads a file saved from an official source (``data/raw/calendars/``, written by
``python -m iice.calendars fetch``) and writes ``data/calendars/business/<CAL>.csv`` or
``data/calendars/publication/<INDEX>.csv``. A date that no source states is never written, and
every file declares the window it covers.
"""

from .business import (
    easter_sunday,
    parse_fed_k8,
    parse_govuk_bank_holidays,
    parse_sifma_us,
    target2_holidays,
)
from .publication import (
    parse_eurostat_events,
    parse_insee_ipc,
    parse_ons_ics,
    parse_statjp_schedule,
)

__all__ = [
    "easter_sunday",
    "parse_eurostat_events",
    "parse_fed_k8",
    "parse_govuk_bank_holidays",
    "parse_insee_ipc",
    "parse_ons_ics",
    "parse_sifma_us",
    "parse_statjp_schedule",
    "target2_holidays",
]
