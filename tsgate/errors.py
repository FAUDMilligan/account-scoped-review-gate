"""Exceptions raised by the review gate.

Every control in the architecture fails loudly with one of these, so a blocked
action is visible to the caller and (where it matters) written to the audit log.
"""


class GateError(Exception):
    """Base class for all review-gate errors."""


class TaggingError(GateError):
    """Evidence was missing a case/account tag, or the tag did not match the case (FR-02)."""


class CrossCaseAccessError(GateError):
    """Something tried to read or use evidence that belongs to a different case (FR-01)."""


class PermissionDenied(GateError):
    """The actor's role does not allow this operation (NFR-08)."""


class InvalidTransition(GateError):
    """The case is not in a state that allows this step."""


class ReviewRequired(GateError):
    """An enforcement action or disclosure was attempted without a valid approval (FR-06, FR-07, FR-11)."""


class EscalationRequired(GateError):
    """The case is high-stakes and must go through the Policy Lead first (FR-09)."""


class AcknowledgementRequired(GateError):
    """The analyst tried to approve a flagged draft without acknowledging the flags."""


class ImmutableLogError(GateError):
    """Someone tried to edit or delete an audit-log entry (FR-10)."""


class ProviderError(GateError):
    """The AI provider failed or returned something unusable."""
