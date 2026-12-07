"""Historical integrity checks must not relax the root used by live gates."""

from pathlib import Path

from lovspor.forarbeider.policy_trust import (
    RELEASE_NAMESPACE,
    SignedBytes,
    check_historical_signature,
    check_signature,
)
from tests.unit.forarbeider_authorization_support import (
    CHECKED_AT,
    new_key,
    sign,
    signer_line,
    trust_root,
)
from tests.unit.forarbeider_release_control_support import BOT


def test_historical_verification_does_not_unrevoke_the_shared_root(tmp_path: Path) -> None:
    bot = new_key(tmp_path / "keys", "bot")
    root = trust_root(tmp_path / "root", [signer_line(BOT, bot, RELEASE_NAMESPACE)], (bot,))
    signed = SignedBytes(b"published", sign(bot, b"published", RELEASE_NAMESPACE))
    revoked, revoked_blobs = root.revoked, root.revoked_blobs
    assert revoked and revoked_blobs

    historical = check_historical_signature(root, signed, RELEASE_NAMESPACE, CHECKED_AT)
    live = check_signature(root, signed, RELEASE_NAMESPACE, CHECKED_AT)

    assert historical.verified
    assert (root.revoked, root.revoked_blobs) == (revoked, revoked_blobs)
    assert (live.verified, live.reason) == (False, "signer_key_revoked")
