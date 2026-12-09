"""Source-level license safety regression gates (not an EVM execution test)."""
import pathlib
import re
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOL = ROOT / "src/CYBRABinaryMixerLicense.sol"
SCRIPT = ROOT / "bin/cybra_creation_license.sh"


class LicenseSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contract = SOL.read_text(encoding="utf-8")

    def test_license_contract_exists_and_has_expected_interface(self):
        for name in ("registerModule", "recordEvidence", "activate", "blockLicense", "isLicensed"):
            with self.subTest(function=name):
                self.assertRegex(self.contract, r"function\s+" + name + r"\s*\(")

    def test_sensitive_mutations_require_authority(self):
        for name in ("registerModule", "recordEvidence", "activate", "blockLicense"):
            with self.subTest(function=name):
                self.assertRegex(self.contract, r"function\s+" + name + r"\s*\([^)]*\)\s+external\s+onlyAuthority\b")

    def test_activation_requires_evidence_unblocked_and_true100(self):
        body = self.contract.split("function activate(", 1)[1].split("function blockLicense(", 1)[0]
        for condition in ("MODULE_NOT_REGISTERED", "EVIDENCE_REQUIRED", "LICENSE_BLOCKED", "CYBRA_TRUE100_REQUIRED"):
            with self.subTest(condition=condition):
                self.assertIn(condition, body)

    def test_license_query_checks_active_evidence_unblocked_and_level(self):
        body = self.contract.split("function isLicensed(", 1)[1]
        for condition in ("l.evidenceHash", "l.active", "!l.blocked", "levelController.true100()"):
            with self.subTest(condition=condition):
                self.assertIn(condition, body)

    def test_creation_license_script_bash_syntax(self):
        result = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
