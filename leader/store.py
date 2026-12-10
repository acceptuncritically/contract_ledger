"""SQLite 台账。

选 SQLite 不是图省事：合同台账天然是单机、少量并发、需要事务的负载，
一个文件就能备份、能拷给同事，比连一个数据库服务现实得多。
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path

from leader.config.config import DB_PATH
from leader.models.models import Contract, Issue, Level

SCHEMA = """
CREATE TABLE IF NOT EXISTS contracts (
    path             TEXT PRIMARY KEY,
    sha256           TEXT NOT NULL,
    title            TEXT NOT NULL,
    contract_no      TEXT,
    party_a          TEXT,
    party_b          TEXT,
    amount_total     REAL,
    amount_uppercase TEXT,
    sign_date        TEXT,
    effective_date   TEXT,
    expire_date      TEXT,
    payment_terms    TEXT,
    auto_renew       INTEGER,
    breach_clause    TEXT,
    dispute_clause   TEXT,
    issues           TEXT,
    risks            TEXT,
    unverified       TEXT,
    status           TEXT NOT NULL DEFAULT 'pending',
    extracted_at     TEXT
);
CREATE INDEX IF NOT EXISTS idx_expire ON contracts(expire_date);
CREATE INDEX IF NOT EXISTS idx_status ON contracts(status);
"""


class Store:
    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path or DB_PATH)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # ---------- 写入 ----------
    def upsert(self, contract: Contract) -> None:
        self.conn.execute(
            """
            INSERT INTO contracts (path, sha256, title, contract_no, party_a, party_b,
                amount_total, amount_uppercase, sign_date, effective_date, expire_date,
                payment_terms, auto_renew, breach_clause, dispute_clause,
                issues, risks, unverified, status, extracted_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(path) DO UPDATE SET
                sha256=excluded.sha256, title=excluded.title, contract_no=excluded.contract_no,
                party_a=excluded.party_a, party_b=excluded.party_b,
                amount_total=excluded.amount_total, amount_uppercase=excluded.amount_uppercase,
                sign_date=excluded.sign_date, effective_date=excluded.effective_date,
                expire_date=excluded.expire_date, payment_terms=excluded.payment_terms,
                auto_renew=excluded.auto_renew, breach_clause=excluded.breach_clause,
                dispute_clause=excluded.dispute_clause, issues=excluded.issues,
                risks=excluded.risks, unverified=excluded.unverified,
                status=excluded.status, extracted_at=excluded.extracted_at
            """,
            (
                contract.path,
                contract.sha256,
                contract.title,
                contract.contract_no,
                contract.party_a,
                contract.party_b,
                contract.amount_total,
                contract.amount_uppercase,
                contract.sign_date.isoformat() if contract.sign_date else None,
                contract.effective_date.isoformat() if contract.effective_date else None,
                contract.expire_date.isoformat() if contract.expire_date else None,
                contract.payment_terms,
                None if contract.auto_renew is None else int(contract.auto_renew),
                contract.breach_clause,
                contract.dispute_clause,
                json.dumps([i.to_dict() for i in contract.issues], ensure_ascii=False),
                json.dumps(contract.risks, ensure_ascii=False),
                json.dumps(contract.unverified_fields, ensure_ascii=False),
                contract.status,
                contract.extracted_at,
            ),
        )
        self.conn.commit()

    def set_status(self, path: str, status: str) -> None:
        self.conn.execute("UPDATE contracts SET status=? WHERE path=?", (status, path))
        self.conn.commit()

    def remove_missing(self, alive: set[str]) -> int:
        """清理源文件已被删除的记录，避免台账里留下幽灵合同。"""
        rows = self.conn.execute("SELECT path FROM contracts").fetchall()
        gone = [r["path"] for r in rows if r["path"] not in alive]
        for path in gone:
            self.conn.execute("DELETE FROM contracts WHERE path=?", (path,))
        self.conn.commit()
        return len(gone)

    # ---------- 读取 ----------
    def known_hashes(self) -> dict[str, str]:
        rows = self.conn.execute("SELECT path, sha256 FROM contracts").fetchall()
        return {r["path"]: r["sha256"] for r in rows}

    def get(self, path: str) -> Contract | None:
        row = self.conn.execute("SELECT * FROM contracts WHERE path=?", (path,)).fetchone()
        return self._to_contract(row) if row else None

    def all(self, status: str | None = None) -> list[Contract]:
        sql = "SELECT * FROM contracts"
        args: tuple = ()
        if status:
            sql += " WHERE status=?"
            args = (status,)
        sql += " ORDER BY (expire_date IS NULL), expire_date"
        return [self._to_contract(r) for r in self.conn.execute(sql, args).fetchall()]

    def expiring(self, days: int = 60, today: date | None = None) -> list[Contract]:
        today = today or date.today()
        limit = today.toordinal() + days
        out = []
        for c in self.all():
            if c.expire_date and today.toordinal() <= c.expire_date.toordinal() <= limit:
                out.append(c)
        return out

    @staticmethod
    def _to_contract(row: sqlite3.Row) -> Contract:
        issues = [
            Issue(code=i["code"], level=Level(i["level"]), message=i["message"], field_name=i.get("field"))
            for i in json.loads(row["issues"] or "[]")
        ]
        return Contract(
            path=row["path"],
            sha256=row["sha256"],
            title=row["title"],
            contract_no=row["contract_no"],
            party_a=row["party_a"],
            party_b=row["party_b"],
            amount_total=row["amount_total"],
            amount_uppercase=row["amount_uppercase"],
            sign_date=date.fromisoformat(row["sign_date"]) if row["sign_date"] else None,
            effective_date=date.fromisoformat(row["effective_date"]) if row["effective_date"] else None,
            expire_date=date.fromisoformat(row["expire_date"]) if row["expire_date"] else None,
            payment_terms=row["payment_terms"],
            auto_renew=bool(row["auto_renew"]) if row["auto_renew"] is not None else None,
            breach_clause=row["breach_clause"],
            dispute_clause=row["dispute_clause"],
            issues=issues,
            risks=json.loads(row["risks"] or "[]"),
            unverified_fields=json.loads(row["unverified"] or "[]"),
            status=row["status"],
            extracted_at=row["extracted_at"],
        )
