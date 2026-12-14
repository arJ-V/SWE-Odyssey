"""The risk rules contract (contracts/risk_rules.yaml, services/risk_rules/risk_contract.py)."""

import sys
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests" / "processor"))

import processor_fakes  # noqa: E402,F401
import risk_contract  # noqa: E402
from common import events, registry  # noqa: E402
from services.risk_feed import handler as risk_feed  # noqa: E402


class ContractTest(unittest.TestCase):
    def test_reads_the_same_with_yamlish_and_pyyaml(self):
        import yaml
        text = registry.path(risk_contract.CONTRACT).read_text()
        self.assertEqual(yaml.safe_load(text), registry.load_yaml(risk_contract.CONTRACT))

    def test_the_contract_agrees_with_the_feed_and_the_event(self):
        """ll-risk-feed keys windows on the contract's identity, which the counted event carries."""
        self.assertEqual(risk_contract.problems(), [])

    def test_every_rule_and_score_is_usable(self):
        self.assertEqual(risk_contract.rule_problems(), [])
        self.assertEqual(risk_contract.score_problems(), [])


class DriftTest(unittest.TestCase):
    """What `risk-rules check` finds when the feed or the event moves away from the contract."""

    def identity(self):
        return risk_contract.signals()["identity"]

    def test_a_feed_that_keys_on_another_field(self):
        with mock.patch.object(risk_feed, "signal_key", lambda d: f"payer:{d['other']}" if d.get("other") else None):
            found = risk_contract.identity_problems()
        self.assertTrue(any("does not key windows on" in p for p in found), found)

    def test_an_event_that_no_longer_carries_the_identity(self):
        identity = self.identity()
        real = events.schema_for

        def without(detail_type, version):
            schema = dict(real(detail_type, version))
            schema["properties"] = {k: v for k, v in schema["properties"].items() if k != identity}
            return schema
        with mock.patch.object(events, "schema_for", without):
            found = risk_contract.identity_problems()
        self.assertTrue(any(f"{identity!r} is not a field of EntryPosted" in p for p in found), found)

    def test_rule_problems_name_the_rule(self):
        bad = {"r1": {"scope": "week", "severity": "urgent", "when": {"payments_at_least": 0, "speed": 3}},
               "r2": {"scope": "day", "severity": "low", "when": {"amount_at_least": "12.345"}, "suppress_hours": -1}}
        with mock.patch.object(risk_contract, "rules", lambda: bad):
            found = risk_contract.rule_problems()
        text = "\n".join(found)
        for expected in ("rules.r1: scope", "rules.r1: severity", "unknown: speed", "payments_at_least must be",
                         "rules.r2: amount_at_least", "rules.r2: suppress_hours"):
            self.assertIn(expected, text)

    def test_bands_must_end_open_and_rise(self):
        spec = dict(risk_contract.scores(), bands=[{"band": "low", "below": 40}, {"band": "mid", "below": 20},
                                                   {"band": "high", "below": 90}])
        with mock.patch.object(risk_contract, "scores", lambda: spec):
            found = risk_contract.score_problems()
        self.assertEqual(len(found), 2, found)

    def test_band_of(self):
        self.assertEqual([risk_contract.band_of(s) for s in (0, 19, 20, 44, 45, 500)],
                         ["low", "low", "elevated", "elevated", "high", "high"])


if __name__ == "__main__":
    unittest.main()
