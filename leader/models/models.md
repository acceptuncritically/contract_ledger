## 一、不只是"装参数"，而是"立规矩"（数据契约）

定义类的那一刻，你其实是在写一份**契约**：

```python
    issues: list[Issue] = field(default_factory=list)            # 113
    risks: list[dict] = field(default_factory=list)              # 114
    unverified_fields: list[str] = field(default_factory=list)   # 115
    status: str = "pending"  # pending / accepted / rejected     # 116
   
```

> 只要是 `Result`，里面的 `issues` 就一定是一个**列表**，而且列表里装的**必须是 `Issue` 对象**。

对比字典的两种失明：

| 问题 | 用 dict | 用类 |
| --- | --- | --- |
| 键名拼错 | 运行时才 `KeyError` | IDE 立刻标红，属性不存在 |
| 类型不明 | `issues` 里是字符串还是字典？靠注释 | 类型注解写死在类上，可被 mypy 检查 |
| 字段缺失 | 少一个键也能跑，下游才炸 | 构造时就报错 |
| 自动补全 | 无 | `obj.` 之后 IDE 直接列出全部字段 |

> 顺带一个坑：`field(default_factory=list)` 不能写成 `= []`。
> 因为 `= []` 的可变默认值在**所有实例之间共享**，一个对象 append 了，另一个对象也会"莫名其妙"多出一条。

---

## 二、封装

面向对象里的**封装**：一个类不仅装数据（属性），还装行为（方法）。

两个典型例子：

**1. `to_row()`：把对象拍平成导出格式**

```python
def to_row(self) -> dict:
    return {
        "合同名称": self.title,
        "签约方": self.party_pair,
        "合同编号": self.contract_no or "",
        "到期日": self.expire_at.isoformat() if self.expire_at else "",
    }
```

不需要知道对象内部长什么样，只要 `obj.to_row()` 就能拿到丢给 Pandas 的字典。**格式的细节被关在类里面**，将来要改列名、加列，只改这一处，全项目生效。

**2. `party_pair`：实时计算出来的属性**

```python
@property
def party_pair(self) -> str:
    #每次访问contract.party_pair时,都会现算
    if self.party_a and self.party_b:
        return f"{self.party_a} ↔ {self.party_b}"
    return "?"
```

它不是存下来的数据，而是**每次访问时算出来的**。这样就不存在改了party_a,却没有同步到party_pair—— 冗余状态消失了，一致性由结构保证。

---

## 三、职责分离

看一条典型的数据处理流水线，你会看到三种完全不同的类：

| 类 | 职责 | 它不关心什么 |
| --- | --- | --- |
| `Contract`（业务对象） | 存原始数据：甲乙方、合同号、到期时间 | 校验规则、导出格式 |
| `Issue`（问题） | 描述一条具体错误：缺编号、日期格式错 | 是哪份合同出的问题 |
| `Result`（结果） | 汇总状态：有没有问题、风险多大、能不能过 | 合同正文写了什么 |

如果把它们全塞进一个巨大的 `Contract` 类，它会什么都干、什么都干不干净 —— 这就是**上帝类（God Object）**。改一处不敢动另一处

拆开的本质是：**让每个类只回答一个问题**。`Issue` 只管"这是一条什么样的问题"，
---

## 四、解耦与流转

因为有了这些边界清晰的类，模块之间才能各干各的：

```
解析模块            校验模块              导出模块
PDF/Word  ──▶  Contract  ──▶  Result  ──▶  Excel / 邮件
              （领域模型）     （结果模型）   （to_row / 模板）
```

- **解析模块**：把 PDF/Word 变成 `Contract` 对象。它不知道后面要校验什么。
- **校验模块**：读 `Contract`，产出 `Result`。它不知道结果会导出成 Excel 还是邮件。
- **导出模块**：读 `Result` 调 `to_row()` 出表格，或读 `Contract` 生成通知邮件。它不知道数据是从哪来的。

三个模块唯一的耦合点是**类的定义**。想换掉解析器（比如从 pdfplumber 换成 OCR），只要它还能吐出 `Contract`，下游一行不用改。

---

## 五、一份能跑的骨架

把上面四件事拼起来，最小可用的版本长这样：

```python
from dataclasses import dataclass, field
from datetime import date
from enum import Enum


class Severity(str, Enum):
    INFO = "info"
    WARN = "warn"
    ERROR = "error"


@dataclass
class Issue:
    code: str
    message: str
    severity: Severity = Severity.WARN

    def to_row(self) -> dict:
        return {"code": self.code, "message": self.message, "severity": self.severity.value}


@dataclass
class Contract:
    title: str
    party_a: str
    party_b: str | None
    contract_no: str | None = None
    expire_at: date | None = None

    @property
    def party_pair(self) -> str:
        if self.party_a and self.party_b:
            return f"{self.party_a} ↔ {self.party_b}"
        return "?"

    def to_row(self) -> dict:
        return {
            "合同名称": self.title,
            "签约方": self.party_pair,
            "合同编号": self.contract_no or "",
            "到期日": self.expire_at.isoformat() if self.expire_at else "",
        }


@dataclass
class CheckResult:
    contract: Contract
    issues: list[Issue] = field(default_factory=list)

    @property
    def status(self) -> str:
        if any(i.severity is Severity.ERROR for i in self.issues):
            return "rejected"
        return "warning" if self.issues else "passed"

    def to_row(self) -> dict:
        row = self.contract.to_row()
        row["状态"] = self.status
        row["问题数"] = len(self.issues)
        row["问题明细"] = "; ".join(i.message for i in self.issues)
        return row


def check(contract: Contract) -> CheckResult:
    """校验模块：只依赖 Contract，不依赖任何 IO。"""
    result = CheckResult(contract=contract)
    if not contract.contract_no:
        result.issues.append(Issue("MISSING_CONTRACT_NO", "缺少合同编号", Severity.ERROR))
    if contract.expire_at and contract.expire_at < date.today():
        result.issues.append(Issue("EXPIRED", "合同已过期", Severity.ERROR))
    if contract.party_b is None:
        result.issues.append(Issue("MISSING_PARTY_B", "未填写乙方", Severity.WARN))
    return result


if __name__ == "__main__":
    c = Contract(title="XX合同", party_a="张三", party_b=None)
    r = check(c)
    print(r.status)      # rejected
    print(r.to_row())    # {'合同名称': 'XX合同', '签约方': '?', ...}
```

导出成 Excel 只需一行（需 pandas）：

```python
# rows = [check(c).to_row() for c in contracts]
# pd.DataFrame(rows).to_excel("结果.xlsx", index=False)
```

---

## 六、什么时候用dict 

这些场景用 dict 更合适：

- **纯配置**：`{"timeout": 30, "retries": 3}`，扁平、只读、一次用完。
- **函数内部的临时结构**：活不过 20 行代码的东西。
- **外部 JSON 原样透传**：你只是转发给下一个服务，根本没打算理解它。

更实用的判断标准是**边界思维**：

> 系统边界处用 dict（或 Pydantic Schema），领域内部用类。

外部世界给的是 JSON，就让它以 dict 进来，最后一件事再转回 dict。中间那一段，全部用类型明确的类来跑。这也是 FastAPI、Django、数据工程里最常见的分层方式。

---

## 总结。

深一层的原因有四条：

1. **立规矩**：类是一份数据契约，把类型错误从运行时提前到编辑时。
2. **封装**：把计算逻辑（`party_pair`）和格式化逻辑（`to_row`）绑在数据身上，调用者只管调用。
3. **职责分离**：`Contract` / `Issue` / `Result` 各管一件事。
4. **解耦**：模块之间只通过类定义耦合，替换任何一环都不牵动全局。

