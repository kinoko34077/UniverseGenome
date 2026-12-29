"""O3-B original readback fixtures only: no actual h0/seed/world acquisition."""
from copy import deepcopy
import hashlib
import json
import unittest
from unittest.mock import patch

from research.outer_l3_h0_original_readback_393 import (
    UNKNOWN, UNATTESTED, SuppliedOriginal, TrainingOriginals, check_training_originals,
)
from research.transduction_audit_120 import canonical_digest
from tests.test_outer_l3_h0_cohort_393 import proposal


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def supplied(raw: bytes, ref="fixture-only-original", source="a" * 40):
    return SuppliedOriginal(raw, ref, source)


def manifest_and_originals():
    manifest = proposal()  # Reuse existing synthetic IDs, NEVER native seeds.
    originals = {}
    for row in manifest["training"]:
        snapshot = {
            "format_version": 2, "kind": "UniverseGenomePhase1", "seed": row["seed_id"],
            "generation": row["h0_generation"], "config": {}, "arrays": {},
        }
        # Intentionally noncanonical formatting; retain actual SHA separately.
        raw_snapshot = json.dumps(snapshot, indent=2).encode("utf-8")
        case = b"opaque-case-fixture"
        row["h0_snapshot_sha256"] = canonical_digest(snapshot)
        row["h0_case_sha256"] = digest(case)
        originals[row["seed_id"]] = TrainingOriginals(
            supplied(raw_snapshot), supplied(case, "fixture-only-case"),
        )
    return manifest, originals


class OriginalReadbackSourceOnly(unittest.TestCase):
    def assertNoAuthority(self, result):
        for flag in ("source_provenance_verified", "h0_only_eligibility_verified",
                     "exposure_ledger_complete", "actual_physics_executed",
                     "approved_for_outer_evaluation", "independent_validation",
                     "learning_claim"):
            self.assertIs(getattr(result, flag), False)

    def test_missing_bytes_are_unknown_not_empty_or_attested(self):
        manifest, originals = manifest_and_originals()
        result = check_training_originals(manifest, {})
        self.assertEqual(result.status, UNKNOWN)
        self.assertTrue(all(r.snapshot is None and r.case is None for r in result.training))
        self.assertNoAuthority(result)
        seed = manifest["training"][0]["seed_id"]
        result = check_training_originals(manifest, {
            seed: TrainingOriginals(snapshot=originals[seed].snapshot),
        })
        self.assertEqual(result.status, UNKNOWN)
        self.assertEqual(result.training[0].snapshot.raw_sha256, digest(originals[seed].snapshot.raw))
        self.assertIsNone(result.training[0].case)
        self.assertNoAuthority(result)

    def test_matching_all_raw_bytes_never_attests_source_or_eligibility(self):
        manifest, originals = manifest_and_originals()
        exposure = supplied(b"opaque-exposure-fixture", "fixture-only-exposure", "b" * 40)
        with patch("core.physics.step", side_effect=AssertionError("no physics")), \
             patch("core.physics.create_universe", side_effect=AssertionError("no world")), \
             patch("core.state.UniverseState.from_snapshot", side_effect=AssertionError("no state")):
            result = check_training_originals(
                manifest, originals, exposure_original=exposure,
                exposure_expected_sha256=digest(exposure.raw),
            )
        self.assertEqual(result.status, UNATTESTED)
        self.assertTrue(result.exposure_claimed_digest_matches)
        self.assertNoAuthority(result)
        for row, checked in zip(manifest["training"], result.training):
            source = originals[row["seed_id"]].snapshot
            self.assertNotEqual(checked.snapshot.raw_sha256, row["h0_snapshot_sha256"])
            self.assertEqual(checked.snapshot.raw_sha256, digest(source.raw))
            self.assertNotEqual(checked.snapshot.claimed_producer_source_sha, row["source_sha"])
            self.assertEqual(checked.case.raw_sha256, row["h0_case_sha256"])

    def test_validation_or_unknown_inputs_are_rejected_before_parsing(self):
        manifest, originals = manifest_and_originals()
        validation = manifest["validation"][0]["seed_id"]
        for invalid in (validation, -1, True):
            with self.subTest(key=invalid), self.assertRaisesRegex(
                ValueError, "only declared training"
            ):
                check_training_originals(manifest, {**originals, invalid: object()})

    def test_snapshot_identity_and_digest_conflicts_fail(self):
        manifest, originals = manifest_and_originals()
        row = manifest["training"][0]
        seed = row["seed_id"]
        pair = originals[seed]
        wrong = json.loads(pair.snapshot.raw)
        wrong["generation"] += 1
        manifest["training"][0]["h0_snapshot_sha256"] = canonical_digest(wrong)
        with self.assertRaisesRegex(ValueError, "header"):
            check_training_originals(manifest, {
                seed: TrainingOriginals(supplied(json.dumps(wrong).encode()), pair.case),
            })
        manifest, originals = manifest_and_originals()
        wrong = json.loads(pair.snapshot.raw)
        wrong["arrays"] = {"latent": [1]}
        with self.assertRaisesRegex(ValueError, "canonical digest"):
            check_training_originals(manifest, {
                seed: TrainingOriginals(supplied(json.dumps(wrong).encode()), pair.case),
            })

    def test_ambiguous_or_nonfinite_snapshot_rejected(self):
        manifest, originals = manifest_and_originals()
        seed = manifest["training"][0]["seed_id"]
        for raw in (b'{"seed": 1, "seed": 2}', b'{"x": NaN}', b'{"x": 1e309}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                check_training_originals(manifest, {seed: TrainingOriginals(supplied(raw))})

    def test_case_digest_or_producer_conflict_rejected(self):
        manifest, originals = manifest_and_originals()
        seed = manifest["training"][0]["seed_id"]
        pair = originals[seed]
        with self.assertRaisesRegex(ValueError, "case raw digest"):
            check_training_originals(manifest, {
                seed: TrainingOriginals(pair.snapshot, supplied(b"changed")),
            })
        with self.assertRaisesRegex(ValueError, "conflicting producer"):
            check_training_originals(manifest, {
                seed: TrainingOriginals(pair.snapshot, supplied(pair.case.raw, source="b" * 40)),
            })

    def test_exposure_raw_and_expected_digest_both_necessary_but_not_authority(self):
        manifest, originals = manifest_and_originals()
        exposure = supplied(b"opaque-exposure-fixture")
        for kwargs in ({"exposure_original": exposure},
                       {"exposure_expected_sha256": digest(exposure.raw)}):
            result = check_training_originals(manifest, originals, **kwargs)
            self.assertEqual(result.status, UNKNOWN)
            self.assertFalse(result.exposure_claimed_digest_matches)
            self.assertNoAuthority(result)
        with self.assertRaisesRegex(ValueError, "raw digest mismatch"):
            check_training_originals(
                manifest, originals, exposure_original=exposure,
                exposure_expected_sha256="f" * 64,
            )

    def test_existing_proposal_exclusions_cannot_be_bypassed(self):
        manifest, originals = manifest_and_originals()
        manifest = deepcopy(manifest)
        manifest["additional_exposed_seeds"] = [manifest["training"][0]["seed_id"]]
        with self.assertRaisesRegex(ValueError, "exposed"):
            check_training_originals(manifest, originals)


if __name__ == "__main__":
    unittest.main()
