import unittest

from evaluations.financegym_v2.evaluator.repair21 import operands, verify


class EvidenceChecks(unittest.TestCase):
    def test_portable_proof(self):
        self.assertEqual(verify.verify()["remaining_authority"], "0")

    def test_wrong_year_sign_unit_row_and_near_number(self):
        def check(t):
            return operands.verify_row(
                54, "millions", "2021 2020", "Net sales", "1,320 830", {"54": [t]}
            )

        good = "In millions, 2021 2020 Net sales $ 1,320 $ 830 "
        self.assertEqual(check(good), "row and heading")
        for invalid in ("2020 2021", "2019 2020"):
            self.assertEqual(check(good.replace("2021 2020", invalid)), "row only")
        self.assertEqual(check(good.replace("millions", "thousands")), "row only")
        for bad in ("8300", "830.5", "(830)", "8 30", "890"):
            self.assertEqual(check(good.replace("830", bad)), "absent")
        self.assertEqual(check(good.replace("Net sales", "Sales expense")), "absent")
