"""AR7c-1: the read-only reader that makes a protection observation (#1046).

:func:`observe` asks GitHub for exactly the responses the verifier needs,
through a :class:`Get` transport, and records each one raw. It decides
nothing, and every path is built from the reviewed expectation:

- the caller cannot add a response;
- the caller cannot rename a path;
- the caller cannot edit a body before it is recorded.

**GET only.** A :class:`Get` is a callable from a path to a status and a
parsed JSON body. The reader has no other verb and no way to send a body. A
real transport is not part of this PR: it would hold the reader App's
installation token, read-only by contract, which ``reader_read_only`` checks
from the token's own grant. Tests drive the reader with recorded fixtures.

**The token grant.** The reader App's installation token response is
recorded as ``reader_grant``, with the token itself removed. That response
is what states the token's permissions. GitHub offers no endpoint where a
token reads its own permissions back.
"""

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any, Protocol

from lovspor.forarbeider.github_protection_facts import (
    READER_APP,
    READER_GRANT,
    effective_path,
    installation_path,
    installation_repos_path,
    keys_path,
    org_rulesets_path,
    repo_path,
    ruleset_path,
    rulesets_path,
)
from lovspor.forarbeider.github_protection_models import (
    ApiResponse,
    Observation,
    ProtectionExpectation,
)


class Get(Protocol):
    def __call__(self, path: str) -> tuple[int, Any]: ...


def _paths(expectation: ProtectionExpectation) -> list[str]:
    paths = [
        repo_path(expectation),
        rulesets_path(expectation),
        effective_path(expectation),
        keys_path(expectation),
        READER_APP,
    ]
    if expectation.runner is not None:
        paths.append(installation_path(expectation))
        paths.append(installation_repos_path(expectation.runner.installation_id))
    if expectation.owner_type == "Organization":
        paths.append(org_rulesets_path(expectation))
    return paths


def _ruleset_ids(body: Any) -> list[int]:
    if not isinstance(body, list):
        return []
    return [e["id"] for e in body if isinstance(e, dict) and isinstance(e.get("id"), int)]


def observe(
    expectation: ProtectionExpectation,
    get: Get,
    grant: Mapping[str, Any],
    clock: Callable[[], datetime],
) -> Observation:
    """Read every response the verifier needs, then stamp the observation when reading ended."""
    responses: list[ApiResponse] = []

    def read(path: str) -> Any:
        status, body = get(path)
        responses.append(ApiResponse(path=path, status=status, fetched_at=clock(), body=body))
        return body

    for path in _paths(expectation):
        body = read(path)
        if path == rulesets_path(expectation):
            for ruleset_id in _ruleset_ids(body):
                read(ruleset_path(expectation, ruleset_id))
    without_token = {key: value for key, value in grant.items() if key != "token"}
    responses.append(
        ApiResponse(path=READER_GRANT, status=200, fetched_at=clock(), body=without_token)
    )
    return Observation(observed_at=clock(), responses=tuple(responses))
