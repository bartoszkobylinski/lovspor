"""AR7c-3: the engine's reviewed configuration of its own read-only GitHub reader (#1046).

The trusted send recheck (:mod:`~lovspor.forarbeider.github_recheck`) reads
GitHub itself. What it reads with, and what it must find, comes from one
file that ships with the engine, ``trust/github-reader``, whose SHA-256 is
pinned in code by :data:`ENGINE_READER_CONFIG_SHA256`. This is the pattern of
the trust root and the log registry:

- :func:`load_reader_config` takes no directory and no bytes, so a caller can
  neither supply the configuration nor override it;
- a file whose bytes do not match the pin is ``reader_config_not_engine_pinned``;
- no file, or no pin, is ``reader_unconfigured``.

**Shipped state.** Neither the file nor the pin exists, so every trusted
recheck is refused, and ``ar7_repository_settings`` stays ``unavailable``.
Configuring it is an owner act (an App, its installation, its private key on
the engine host) followed by one reviewed engine change of the file and the
pin together.

**What the configuration names:**

- the API host, which can only be ``api.github.com``;
- the **reader App**: id, slug and installation. It is neither the observer
  (which can write rulesets) nor the runner (which can write contents);
- where its private key lives on the engine host: an absolute path, outside
  the repository, readable by the engine user alone. The key is the client
  credential; the configuration never holds it;
- the reviewed observation expectation (AR7c-2): repository, its id, refs,
  writers, runner, and the observer App.

The reader's token scope is not configurable: it is :data:`READER_SCOPE`, the
least that shows rulesets and deploy keys, requested down-scoped to the one
repository at every mint.
"""

from hashlib import sha256
from pathlib import Path, PurePosixPath
from typing import Final, Literal, Self

from pydantic import ValidationError, model_validator

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.github_observation_models import ObservationExpectation
from lovspor.forarbeider.github_protection_models import ProtectionExpectation
from lovspor.forarbeider.policy_trust import TRUST_DIRECTORY
from lovspor.forarbeider.publication_execution_models import AppIdentity
from lovspor.forarbeider.version_models import Frozen, NonBlank, canonical_text

API_HOST: Final = "api.github.com"
#: The reader token's exact permissions: rulesets and deploy keys need Administration: read.
READER_SCOPE: Final = {"administration": "read", "metadata": "read"}
CONFIG_FILE: Final = "github-reader"
MAX_CONFIG_BYTES: Final = 64 * 1024
#: The pinned digest of ``trust/github-reader``; ``None`` while none is configured.
ENGINE_READER_CONFIG_SHA256: str | None = None
_DIRECTORY: Final = TRUST_DIRECTORY


class ReaderConfig(Frozen):
    """The engine's own reader, and what it must find; never supplied by a caller."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_github_reader_config"] = "forarbeider_github_reader_config"
    api_host: Literal["api.github.com"] = API_HOST
    reader: AppIdentity
    private_key_file: NonBlank
    expectation: ObservationExpectation

    @model_validator(mode="after")
    def _apart(self) -> Self:
        runner = self.expectation.protection.runner
        if self.reader.app_id == self.expectation.observer.app_id:
            raise ValueError("the reader App is never the observer App")
        if runner is not None and self.reader.app_id == runner.app_id:
            raise ValueError("the reader App is never the runner App")
        if not PurePosixPath(self.private_key_file).is_absolute():
            raise ValueError("the private key file is an absolute path on the engine host")
        return self

    @property
    def send_expectation(self) -> ProtectionExpectation:
        """The protection expectation as the reader reads it: its own App, no runner pages.

        A reader App's installation token cannot read another App's
        installation, so the runner's identity stays the observer evidence's
        to show. Everything else is the reviewed expectation.
        """
        reviewed = self.expectation.protection.model_dump()
        reviewed |= {"reader_app_id": self.reader.app_id, "path": "B", "runner": None}
        return ProtectionExpectation.model_validate(reviewed)


def _refused(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.RELEASE_NOT_ELIGIBLE, detail)


def parse_reader_config(data: bytes) -> ReaderConfig:
    """The configuration in ``data``, which must be its own canonical form."""
    try:
        config = ReaderConfig.model_validate_json(data)
    except ValidationError as error:
        raise _refused(f"reader_config_malformed: {error.errors()[0]['msg']}") from error
    if canonical_text(config).encode() != data:
        raise _refused("reader_config_malformed: not canonical")
    return config


def engine_directory() -> Path:
    """The engine's trust directory: the reader configuration beside the trust root."""
    return Path(_DIRECTORY)


def load_reader_config() -> ReaderConfig:
    """The engine's own reader configuration. It takes nothing: no caller can supply one.

    Raises:
        ForarbeiderRefusedError: ``reader_unconfigured``,
            ``reader_config_not_engine_pinned`` or ``reader_config_malformed``.
    """
    path = engine_directory() / CONFIG_FILE
    if ENGINE_READER_CONFIG_SHA256 is None or not path.is_file():
        raise _refused("reader_unconfigured")
    data = path.read_bytes()[: MAX_CONFIG_BYTES + 1]
    if len(data) > MAX_CONFIG_BYTES or sha256(data).hexdigest() != ENGINE_READER_CONFIG_SHA256:
        raise _refused("reader_config_not_engine_pinned")
    return parse_reader_config(data)
