"""FC9 slice 3c-2b-ii: the tombstone lifts a release may rely on and carry (#738).

Owner decision 2026-12-11 (option A, gate change approved): a tombstone stops
blocking a release (``prepare:withdrawn_material``) only for a lift that holds:

- one already published in the base tree (:func:`~lovspor.forarbeider.withdrawal_lift.read_lifts`
  at the check time, never with the historical check); or
- one the owner offers to this preparation, verified at the check time
  (:func:`~lovspor.forarbeider.withdrawal_lift.verify_lift`: the owner's,
  not expired, naming a listed tombstone). The release then carries it,
  ``withdrawals/lifts/<sha256>.json`` and its ``.sig``, so the lift is
  published in the same commit as the material it re-admits.

Without a :class:`Lifting` (no trust root, no check time) nothing is lifted:
every tombstone keeps blocking, fail-closed. An offered lift that is invalid,
already published, lifts an already lifted tombstone, or re-admits nothing
this release publishes halts the preparation; a lift is never carried idle.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import NamedTuple

from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_trust import TrustRoot
from lovspor.forarbeider.withdrawal_lift import (
    lift_path,
    lift_signature_path,
    read_lifts,
    verify_lift,
)
from lovspor.forarbeider.withdrawal_models import TombstoneRegister


class Lifting(NamedTuple):
    """The owner's trust root and the check time, and the lifts offered to this release."""

    root: TrustRoot
    at: datetime
    offered: tuple[SignedRecord, ...] = ()


class Lifts(NamedTuple):
    """Every lifted tombstone; the offered ones, by tombstone; the files that carry them."""

    lifted: frozenset[str]
    offered: frozenset[str]
    files: dict[str, bytes]


NO_LIFTS = Lifts(frozenset(), frozenset(), {})


def lifts_for(
    lifting: Lifting | None, base: Mapping[str, bytes], register: TombstoneRegister | None
) -> Lifts | str:
    """The lifts a release over ``base`` may rely on, or the halt code that refuses them."""
    if lifting is None:
        return NO_LIFTS
    try:
        published = read_lifts(base, register, lifting.root, lifting.at)
    except ForarbeiderRefusedError:
        return "base_tree_inconsistent"
    return _with_offered(lifting, base, register, frozenset(published))


def _with_offered(
    lifting: Lifting,
    base: Mapping[str, bytes],
    register: TombstoneRegister | None,
    published: frozenset[str],
) -> Lifts | str:
    files: dict[str, bytes] = {}
    offered: set[str] = set()
    for item in lifting.offered:
        check = verify_lift(lifting.root, item, register, lifting.at)
        if check.lift is None or check.lift_sha256 is None or not item.signature:
            return "lift_invalid"
        tombstone, path = check.lift.tombstone_id, lift_path(check.lift_sha256)
        if path in base or tombstone in published or tombstone in offered:
            return "lift_repeated"
        offered.add(tombstone)
        files[path] = item.record
        files[lift_signature_path(check.lift_sha256)] = item.signature
    return Lifts(published | offered, frozenset(offered), files)
