import itertools

from porteiro.config import Resident, Tuning
from porteiro.decision import Decider, Recognized
from porteiro.presence import PresenceTracker

MAC_ANA = "aa:aa:aa:aa:aa:01"
MAC_BIA = "aa:aa:aa:aa:aa:02"
MAC_CAI = "aa:aa:aa:aa:aa:03"
ANA_TID, BIA_TID, CAI_TID = 1, 2, 3


def arrive(presence, macs_home, macs_arriving, at=700.0, step=20.0):
    """Seed at t=0 with macs_home only, keep scanning without the arriving
    phones until at-20, then observe them at `at`."""
    t = 0.0
    while t <= at - step:
        presence.observe(set(macs_home), t)
        t += step
    presence.observe(set(macs_home) | set(macs_arriving), at)


def make(arriving=(MAC_ANA,), home=(MAC_CAI,)):
    tuning = Tuning()
    residents = [Resident("Ana", MAC_ANA, 1), Resident("Bia", MAC_BIA, 2),
                 Resident("Caio", MAC_CAI, 3)]
    presence = PresenceTracker([r.mac for r in residents], tuning.absence_s,
                               tuning.arrival_valid_s, tuning.max_scan_gap_s)
    arrive(presence, home, arriving)
    counter = itertools.count(1)
    d = Decider(residents, presence, tuning, new_token=lambda: f"t{next(counter)}")
    return d, presence


def rec(name="Ana", companion=False):
    return Recognized(name, 0.7, companion, b"J")
