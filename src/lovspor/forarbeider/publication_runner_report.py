"""AR7c-8: the runner's own report enters the attempt it executes (#1071, #738).

AR7c-7 made :func:`~lovspor.forarbeider.github_runner_report.produce_report`,
but nothing on the publication path called it: an attempt's
:class:`~lovspor.forarbeider.publication_repository_settings.ProtectionOffer`
carried whatever runner report its caller put there, or none. This module is
the connection, and only that.

**Where.** :func:`~lovspor.forarbeider.publication_execute.execute` calls
:func:`with_runner_report` under the workspace lock, after it derives the
attempt (``_step``: the transaction's next sequence, never a caller's id)
and before :func:`~lovspor.forarbeider.publication_authorize.authorize`. The
request it returns is the one execution goes on with, so authorization
(``ar7_repository_settings``) and AR7c-6's recheck immediately before A6 judge
the same report, for the same attempt and challenge. Each attempt gets its own
report: after a refusal, the next attempt has a new id, and the runner reads
and signs again.

**What it uses.**

- the attempt id ``execute`` derived, and the transaction's own id;
- the runner's credentials from the execution environment
  (:class:`~lovspor.forarbeider.publication_execute.Simulation`'s ``runner``),
  loaded by the runner from its own host
  (:func:`~lovspor.forarbeider.github_runner_report.load_runner_credentials`),
  never from the publication inputs;
- the offer's signed evidence and witness anchor, untouched. The runner's
  report replaces any report the caller offered.

**When it does nothing.**

- no credentials: the offer stays as offered (AR7c-5);
- no offer: there is no evidence to pair a report with, and
  ``ar7_repository_settings`` stays ``unavailable``;
- path B: its publisher is not a GitHub App, so there is no runner report,
  and path B stays blocked (``runner_identity`` is ``unknown``).

**Failure.** A refused report (no approval, no pinned trust root, a key the
engine would not accept, an unread or stale read, another installation)
raises before authorization. Then nothing is recorded, no writer slot is
claimed and nothing is sent; the attempt's id is not consumed. No report is
ever fabricated, and a refusal never becomes a successful simulation.

:class:`~lovspor.forarbeider.publication_execute.Production` carries no
credentials, so it never produces a report, and it stays denied
(``production_execution_disabled``).
"""

from typing import TYPE_CHECKING

from lovspor.forarbeider.github_runner_report import RunnerCredentials, produce_report

if TYPE_CHECKING:
    from lovspor.forarbeider.publication_execute import ExecutionRequest


__all__ = ["RunnerCredentials", "with_runner_report"]


def with_runner_report(
    request: "ExecutionRequest", environment: object, attempt_id: str
) -> "ExecutionRequest":
    """``request`` with the runner's own report for ``attempt_id`` in its offer (path A).

    ``environment`` is ``execute``'s: only a ``Simulation`` carries runner
    credentials; ``Production`` carries none.

    Raises:
        ForarbeiderRefusedError: the refusals of
            :func:`~lovspor.forarbeider.github_runner_report.produce_report`.
    """
    runner = getattr(environment, "runner", None)
    inputs = request.inputs
    offer = inputs.protection
    if runner is None or offer is None or inputs.settings.path != "A":
        return request
    report = produce_report(attempt_id, inputs.transaction.transaction_id, runner)
    reported = inputs._replace(protection=offer._replace(runner_report=report))
    return request._replace(inputs=reported)
