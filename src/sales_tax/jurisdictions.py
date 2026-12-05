"""Address (ZIP or ZIP+4) to jurisdiction lookup against a user-supplied range table."""

from __future__ import annotations

from bisect import bisect_right
from datetime import date

from .loader import parse_zip
from .models import Jurisdiction, Ruleset, ZipRange


class AddressError(LookupError):
    """No range covers the address, or a 5-digit ZIP spans ranges with different jurisdictions."""


class Locator:
    def __init__(self, rules: Ruleset):
        self.rules = rules
        self.ranges = sorted(rules.zip_ranges, key=lambda r: r.low)
        self._lows = [r.low for r in self.ranges]

    def lookup(self, address_zip: str) -> ZipRange:
        value, plus4 = parse_zip(address_zip)
        if plus4:
            i = bisect_right(self._lows, value) - 1
            if i >= 0 and self.ranges[i].low <= value <= self.ranges[i].high:
                return self.ranges[i]
            raise AddressError(f"no jurisdiction range covers {address_zip}")
        lo, hi = value, value + 9999
        hits = [r for r in self.ranges if r.low <= hi and r.high >= lo]
        if not hits:
            raise AddressError(f"no jurisdiction range covers ZIP {address_zip}")
        if len({r.jurisdictions for r in hits}) > 1:
            raise AddressError(f"ZIP {address_zip} spans {len(hits)} ranges with different jurisdictions; give the ZIP+4")
        return hits[0]

    def state_of(self, rng: ZipRange) -> str:
        return self.rules.jurisdictions[rng.jurisdictions[0]].state

    def jurisdictions(self, rng: ZipRange, on: date | None = None) -> list[Jurisdiction]:
        """Jurisdictions of a range, optionally only those with a rate in effect on a date."""
        out = [self.rules.jurisdictions[j] for j in rng.jurisdictions]
        if on is not None:
            out = [j for j in out if j.rate_on(on) is not None]
        return out

    def state_for(self, address_zip: str) -> str:
        return self.state_of(self.lookup(address_zip))
