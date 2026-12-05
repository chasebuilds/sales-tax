"""Exemption certificate validity on a date."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from .models import Certificate

VALID = "valid"
EXPIRED = "expired"
NOT_YET_VALID = "not_yet_valid"
MISSING = "missing"


def status_on(cert: Certificate, on: date) -> str:
    if on < cert.issued:
        return NOT_YET_VALID
    if cert.expires is not None and on > cert.expires:
        return EXPIRED
    return VALID


@dataclass(frozen=True)
class CertCheck:
    status: str
    certificate: Certificate | None

    @property
    def valid(self) -> bool:
        return self.status == VALID


def check(certs: list[Certificate], customer: str, state: str, on: date) -> CertCheck:
    """Best certificate for a customer in a state on a date.

    A valid one wins. Otherwise the most recently expired one is reported, then one not yet valid,
    then MISSING (no certificate for that customer in that state at all).
    """
    mine = [c for c in certs if c.customer == customer and c.state == state]
    by_status: dict[str, list[Certificate]] = {}
    for c in mine:
        by_status.setdefault(status_on(c, on), []).append(c)
    if VALID in by_status:
        best = max(by_status[VALID], key=lambda c: c.expires or date.max)
        return CertCheck(VALID, best)
    if EXPIRED in by_status:
        return CertCheck(EXPIRED, max(by_status[EXPIRED], key=lambda c: c.expires or date.min))
    if NOT_YET_VALID in by_status:
        return CertCheck(NOT_YET_VALID, min(by_status[NOT_YET_VALID], key=lambda c: c.issued))
    return CertCheck(MISSING, None)


def expiring(certs: list[Certificate], on: date, within_days: int) -> list[Certificate]:
    """Certificates valid on `on` that expire within the next `within_days` days."""
    end = on + timedelta(days=within_days)
    return sorted(
        (c for c in certs if status_on(c, on) == VALID and c.expires is not None and c.expires <= end),
        key=lambda c: c.expires or date.max,
    )
