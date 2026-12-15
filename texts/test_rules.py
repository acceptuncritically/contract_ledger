"""规则层单测。这一层不依赖模型，可以放心跑：

    python -m unittest discover -s texts -v
"""

from __future__ import annotations

import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from leader.models.models import Contract, Level
from leader.rules import check, parse_date, parse_uppercase_amount, verify_evidence


class TestUppercaseAmount(unittest.TestCase):
    def test_common_amounts(self):
        cases = {
            "贰拾叁万肆仟伍佰元整": 234500.0,
            "壹佰贰拾万元整": 1200000.0,
            "肆拾捌万元整": 480000.0,
            "壹拾贰万元整": 120000.0,
            "人民币叁佰伍拾元伍角": 350.5,
            "捌仟元整": 8000.0,
            "壹万元整": 10000.0,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertAlmostEqual(parse_uppercase_amount(text), expected, places=2)

    def test_arabic_and_symbols(self):
        self.assertEqual(parse_uppercase_amount("￥234,000.00"), 234000.0)
        self.assertEqual(parse_uppercase_amount("1,200,000"), 1200000.0)

    def test_invalid(self):
        self.assertIsNone(parse_uppercase_amount(""))
        self.assertIsNone(parse_uppercase_amount("详见附件"))


class TestParseDate(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(parse_date("2026-03-17"), date(2026, 3, 17))
        self.assertEqual(parse_date("2026年3月17日"), date(2026, 3, 17))
        self.assertEqual(parse_date("2026/3/17"), date(2026, 3, 17))
        self.assertIsNone(parse_date("自签订之日起生效"))
        self.assertIsNone(parse_date(None))


class TestEvidence(unittest.TestCase):
    def test_verbatim_quote_passes(self):
        source = "本合同总价款为人民币贰拾叁万肆仟伍佰元整（￥234,000.00），含增值税专用发票税率 6%。"
        evidence = {"amount_uppercase": "人民币贰拾叁万肆仟伍佰元整"}
        self.assertEqual(verify_evidence(evidence, source), [])

    def test_fabricated_quote_is_caught(self):
        source = "本合同总价款为人民币贰拾叁万肆仟伍佰元整。"
        evidence = {"payment_terms": "分十期付款，每期支付合同总额的百分之十"}
        self.assertEqual(verify_evidence(evidence, source), ["payment_terms"])

    def test_short_quote_ignored(self):
        self.assertEqual(verify_evidence({"x": "金额"}, "无关内容"), [])


def _contract(**kwargs) -> Contract:
    base = dict(path="a.txt", sha256="0" * 64, title="测试合同", party_a="甲方公司", party_b="乙方公司")
    base.update(kwargs)
    return Contract(**base)


class TestChecks(unittest.TestCase):
    def test_amount_mismatch(self):
        c = _contract(amount_total=234000.0, amount_uppercase="贰拾叁万肆仟伍佰元整")
        codes = {i.code for i in check(c)}
        self.assertIn("AMOUNT_MISMATCH", codes)
        issue = next(i for i in check(c) if i.code == "AMOUNT_MISMATCH")
        self.assertIs(issue.level, Level.HIGH)

    def test_amount_consistent(self):
        c = _contract(amount_total=1200000.0, amount_uppercase="壹佰贰拾万元整")
        self.assertNotIn("AMOUNT_MISMATCH", {i.code for i in check(c)})

    def test_expiring_soon(self):
        today = date(2026, 12, 8)
        c = _contract(expire_date=today + timedelta(days=10))
        codes = {i.code for i in check(c, today=today)}
        self.assertIn("EXPIRING_SOON", codes)

    def test_expired(self):
        today = date(2026, 12, 8)
        c = _contract(expire_date=today - timedelta(days=3))
        self.assertIn("EXPIRED", {i.code for i in check(c, today=today)})

    def test_date_order(self):
        c = _contract(sign_date=date(2026, 5, 1), effective_date=date(2026, 4, 1))
        self.assertIn("DATE_ORDER", {i.code for i in check(c)})

    def test_missing_clauses(self):
        c = _contract(expire_date=date(2030, 1, 1))
        codes = {i.code for i in check(c)}
        self.assertIn("NO_BREACH", codes)
        self.assertIn("NO_DISPUTE", codes)

    def test_auto_renew_flag(self):
        c = _contract(expire_date=date(2030, 1, 1), auto_renew=True)
        self.assertIn("AUTO_RENEW", {i.code for i in check(c)})


if __name__ == "__main__":
    unittest.main(verbosity=2)
