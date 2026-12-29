"""#393 O3-B pre-outcome original-byte readback, never source attestation.

Caller supplies originals from the existing approved archive/read route. No
network, execution, cohort selection, holdout-byte input or seed generation.
An asserted locator or digest is not evidence of authenticity or exposure.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math

from research.outer_l3_h0_cohort_393 import _is_sha, validate_h0_cohort_proposal
from research.transduction_audit_120 import canonical_digest

UNKNOWN = "UNKNOWN_MISSING_ORIGINAL_OR_EXPECTED_DIGEST"
UNATTESTED = "ORIGINAL_DIGESTS_MATCH_SOURCE_UNATTESTED"
_SNAPSHOT_FIELDS = {"format_version", "kind", "generation", "seed", "config", "arrays"}


@dataclass(frozen=True)
class SuppliedOriginal:
    raw: bytes
    claimed_origin_ref: str
    claimed_producer_source_sha: str


@dataclass(frozen=True)
class TrainingOriginals:
    snapshot: SuppliedOriginal | None = None
    case: SuppliedOriginal | None = None


@dataclass(frozen=True)
class OriginalReadback:
    raw_sha256: str
    claimed_origin_ref: str
    claimed_producer_source_sha: str


@dataclass(frozen=True)
class TrainingReadback:
    seed_id: int
    snapshot: OriginalReadback | None
    case: OriginalReadback | None


@dataclass(frozen=True)
class H0OriginalReadback:
    proposal_sha256: str
    training: tuple[TrainingReadback, ...]
    exposure_original: OriginalReadback | None
    exposure_claimed_digest_matches: bool
    status: str
    source_provenance_verified: bool = False
    h0_only_eligibility_verified: bool = False
    exposure_ledger_complete: bool = False
    actual_physics_executed: bool = False
    approved_for_outer_evaluation: bool = False
    independent_validation: bool = False
    learning_claim: bool = False



def _receipt(original: SuppliedOriginal) -> OriginalReadback:
    if (type(original) is not SuppliedOriginal
            or type(original.raw) is not bytes or not original.raw
            or type(original.claimed_origin_ref) is not str
            or not original.claimed_origin_ref.strip()
            or not _is_sha(original.claimed_producer_source_sha, 40)):
        raise ValueError("missing exact original bytes or claimed origin/source reference")
    return OriginalReadback(
        hashlib.sha256(original.raw).hexdigest(),
        original.claimed_origin_ref,
        original.claimed_producer_source_sha,
    )


def _unique_object(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key in original h0 snapshot")
        result[key] = value
    return result


def _invalid_constant(value: str):
    raise ValueError("non-finite number in original h0 snapshot")


def _finite_float(value: str) -> float:
    result = float(value)
    if not math.isfinite(result):
        _invalid_constant(value)
    return result


def _snapshot_readback(original: SuppliedOriginal, row: dict) -> OriginalReadback:
    receipt = _receipt(original)
    # Canonical snapshot digest is the existing native convention; also
    # preserve the SHA of the actual supplied bytes. Never construct a world.
    snapshot = json.loads(original.raw.decode("utf-8"), object_pairs_hook=_unique_object,
                          parse_constant=_invalid_constant, parse_float=_finite_float)
    if (type(snapshot) is not dict or set(snapshot) != _SNAPSHOT_FIELDS
            or type(snapshot["format_version"]) is not int or snapshot["format_version"] != 2
            or snapshot["kind"] != "UniverseGenomePhase1"
            or type(snapshot["seed"]) is not int or snapshot["seed"] != row["seed_id"]
            or type(snapshot["generation"]) is not int
            or snapshot["generation"] != row["h0_generation"]
            or type(snapshot["arrays"]) is not dict or type(snapshot["config"]) is not dict):
        raise ValueError("original h0 snapshot header does not match proposed case")
    if canonical_digest(snapshot) != row["h0_snapshot_sha256"]:
        raise ValueError("original h0 snapshot canonical digest mismatch")
    return receipt


def check_training_originals(
    manifest: dict,
    originals: dict[int, TrainingOriginals],
    *,
    exposure_original: SuppliedOriginal | None = None,
    exposure_expected_sha256: str | None = None,
) -> H0OriginalReadback:
    """Compare available bytes against proposed/claimed digests, not authority.

    Validation cohort bytes are not accepted. Case/exposure bytes remain opaque
    until their independently approved native receipt schemas exist. Matching
    digests neither proves pre-outcome acquisition nor certifies a complete
    exposure history. Missing inputs return UNKNOWN; contradictory bytes fail.
    """
    proposal = validate_h0_cohort_proposal(manifest)
    if (type(originals) is not dict
            or any(type(key) is not int or key not in proposal.training_seed_ids
                   for key in originals)):
        raise ValueError("only declared training original inputs are accepted")
    rows = []
    for row in manifest["training"]:
        seed = row["seed_id"]
        item = originals.get(seed, TrainingOriginals())
        if type(item) is not TrainingOriginals:
            raise ValueError("invalid training original pair")
        snapshot = None if item.snapshot is None else _snapshot_readback(item.snapshot, row)
        case = None if item.case is None else _receipt(item.case)
        if case is not None and case.raw_sha256 != row["h0_case_sha256"]:
            raise ValueError("original h0 case raw digest mismatch")
        if (snapshot is not None and case is not None
                and snapshot.claimed_producer_source_sha != case.claimed_producer_source_sha):
            raise ValueError("training originals claim conflicting producer source")
        rows.append(TrainingReadback(seed, snapshot, case))

    if exposure_expected_sha256 is not None and not _is_sha(exposure_expected_sha256, 64):
        raise ValueError("invalid expected exposure original digest")
    exposure = None if exposure_original is None else _receipt(exposure_original)
    matched = exposure is not None and exposure_expected_sha256 is not None
    if matched and exposure.raw_sha256 != exposure_expected_sha256:
        raise ValueError("exposure original raw digest mismatch")
    complete = matched and all(row.snapshot is not None and row.case is not None for row in rows)
    return H0OriginalReadback(
        proposal.proposal_sha256, tuple(rows), exposure, matched,
        UNATTESTED if complete else UNKNOWN,
    )
