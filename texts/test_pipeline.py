"""流水线集成测试：不调模型，用桩替换抽取与审阅，验证图、规则、落库、导出是否串得起来。

    python -m unittest discover -s texts -p "test_pipeline.py" -v
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from leader.models.models import EvidenceItem, Extracted
from leader.pipeline import run_one
from leader.store import Store

SAMPLES = Path(__file__).resolve().parents[1] / "samples"

FIXTURES: dict[str, Extracted] = {
    "软件开发合同_云启_数擎.txt": Extracted(
        title="软件开发合同",
        contract_no="HT-2026-0317",
        party_a="杭州云启科技有限公司",
        party_b="上海数擎信息技术有限公司",
        amount_total=234000.0,
        amount_uppercase="贰拾叁万肆仟伍佰元整",
        sign_date="2026-03-17",
        effective_date="2026-03-17",
        expire_date="2027-03-16",
        payment_terms="三期付款 30/50/20",
        auto_renew=False,
        breach_clause="乙方逾期交付的，每逾期一日按合同总额的千分之三支付违约金。",
        dispute_clause="提交杭州仲裁委员会仲裁。",
        evidence=[EvidenceItem(field_name="amount_total", quote="本合同总价款为人民币贰拾叁万肆仟伍佰元整")],
    ),
    "采购框架协议_明泰_恒信.txt": Extracted(
        title="采购框架协议",
        contract_no="CG-2026-0088",
        party_a="苏州明泰电子股份有限公司",
        party_b="东莞市恒信精密模具有限公司",
        amount_total=1200000.0,
        amount_uppercase="壹佰贰拾万元整",
        sign_date="2025-12-20",
        effective_date="2026-01-01",
        expire_date="2026-12-31",
        auto_renew=True,
        breach_clause=None,
        dispute_clause="向甲方所在地人民法院提起诉讼。",
        evidence=[],
    ),
    "房屋租赁合同_中关村_智源.txt": Extracted(
        title="房屋租赁合同",
        contract_no="ZL-2025-1120",
        party_a="北京中关村科技园置业有限公司",
        party_b="北京智源数据科技有限公司",
        amount_total=480000.0,
        amount_uppercase="肆拾捌万元整",
        sign_date="2025-11-20",
        effective_date="2026-01-01",
        expire_date="2027-06-30",
        breach_clause=None,
        dispute_clause="提交房屋所在地人民法院诉讼解决。",
        evidence=[],
    ),
    "保密协议_锐思_汇智.txt": Extracted(
        title="保密协议",
        contract_no=None,
        party_a="深圳市锐思半导体有限公司",
        party_b="广州汇智管理咨询有限公司",
        amount_total=None,
        amount_uppercase=None,
        sign_date="2026-04-08",
        effective_date=None,
        expire_date=None,
        breach_clause="接收方应赔偿披露方因此遭受的全部损失。",
        dispute_clause="提交深圳国际仲裁院仲裁。",
        evidence=[],
    ),
}


def fake_extract(doc, llm=None) -> Extracted:
    return FIXTURES[doc.path.name]


class TestPipeline(unittest.TestCase):
    def _run(self, name: str):
        with patch("leader.pipeline.extract_contract", side_effect=fake_extract), patch(
            "leader.pipeline.review_risks", return_value=[]
        ):
            return run_one(SAMPLES / name)

    def test_amount_mismatch_detected(self):
        c = self._run("软件开发合同_云启_数擎.txt")
        codes = {i.code for i in c.issues}
        self.assertIn("AMOUNT_MISMATCH", codes)
        self.assertEqual(c.status, "pending")
        self.assertEqual(c.contract_no, "HT-2026-0317")

    def test_auto_renew_and_missing_breach(self):
        c = self._run("采购框架协议_明泰_恒信.txt")
        codes = {i.code for i in c.issues}
        self.assertIn("AUTO_RENEW", codes)
        self.assertIn("NO_BREACH", codes)
        self.assertNotIn("AMOUNT_MISMATCH", codes)

    def test_missing_breach_clause(self):
        c = self._run("房屋租赁合同_中关村_智源.txt")
        self.assertIn("NO_BREACH", {i.code for i in c.issues})

    def test_non_monetary_contract(self):
        c = self._run("保密协议_锐思_汇智.txt")
        codes = {i.code for i in c.issues}
        self.assertIn("AMOUNT_MISSING", codes)
        self.assertIn("NO_CONTRACT_NO", codes)
        self.assertIn("NO_EXPIRE_DATE", codes)

    def test_retry_when_party_missing(self):
        """第一次抽漏乙方，应当自动重抽一次。"""
        calls = {"n": 0}

        def flaky(doc, llm=None):
            calls["n"] += 1
            data = FIXTURES["房屋租赁合同_中关村_智源.txt"].model_copy()
            if calls["n"] == 1:
                data.party_b = None
            return data

        with patch("leader.pipeline.extract_contract", side_effect=flaky), patch(
            "leader.pipeline.review_risks", return_value=[]
        ):
            contract = run_one(SAMPLES / "房屋租赁合同_中关村_智源.txt")

        self.assertEqual(calls["n"], 2)
        self.assertEqual(contract.party_b, "北京智源数据科技有限公司")


class TestStoreAndExport(unittest.TestCase):
    def test_roundtrip_and_export(self):
        from leader.export import export_markdown, export_xlsx

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            store = Store(tmp_path / "t.db")
            with patch("leader.pipeline.extract_contract", side_effect=fake_extract), patch(
                "leader.pipeline.review_risks", return_value=[]
            ):
                for name in FIXTURES:
                    store.upsert(run_one(SAMPLES / name))

            self.assertEqual(len(store.all()), 4)
            loaded = store.get(str(SAMPLES / "软件开发合同_云启_数擎.txt"))
            self.assertIsNotNone(loaded)
            self.assertAlmostEqual(loaded.amount_total, 234000.0)
            self.assertTrue(any(i.code == "AMOUNT_MISMATCH" for i in loaded.issues))

            xlsx = export_xlsx(store.all(), tmp_path / "台账.xlsx")
            md = export_markdown(store.all(), tmp_path / "报告.md")
            self.assertGreater(xlsx.stat().st_size, 4000)
            self.assertIn("合同台账检查报告", md.read_text(encoding="utf-8"))
            store.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
