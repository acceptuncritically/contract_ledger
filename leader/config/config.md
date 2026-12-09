# 运行配置：`leader/config/config.py`

> 这是一个**进程启动时的配置装配层（bootstrap）**。
> 它在 `import` 的一瞬间确定代码在哪、数据放哪、密钥从哪来、控制台能不能输出中文。
> 之后全项目只消费常量，不再有人到处 `os.getenv`。

---

## 1. 它承担的四个职责

| # | 职责 | 对应代码                                                       | 不做的后果 |
|---|---|------------------------------------------------------------|---|
| 1 | 定位项目根目录 | `ROOT = Path(__file__).resolve().parents[2]`               | 换个目录启动就找不到 `data/`、`samples/` |
| 2 | 把 `.env` 载入进程环境 | `load_env()`                                               | 密钥只能写死在代码里，或误提交到 git |
| 3 | 派生路径与业务常量 | `DATA_DIR` / `DB_PATH` / `SAMPLE_DIR` / `EXPIRY_WARN_DAYS` | 每个模块自己拼路径，改一次要全局搜 |
| 4 | 修正控制台编码 | `setup_console()`                                          | Windows 下打印中文直接 `UnicodeEncodeError` |

这四件事有一个共同特征：**都属于"进程启动前置条件"**。任何一个没做好，后面的业务代码跑起来就是错的。所以它们被集中在一个模块里，且在模块末尾直接执行：

```python
load_env()
setup_console()
```

只要 `import leader.config.config`，装配就完成了。没有 `init()`、不用在 `main()` 里记得调一下——**靠 import 保证，而不是靠自觉**。

---

## 2. 装配流程图

```mermaid
flowchart LR
    A["① 系统 / CI 注入<br/>已存在就保留"] --> ENV
    B["② 项目根 .env<br/>只填充缺失项"] --> ENV
    C["③ 代码里的 default<br/>最后的兜底值"] --> ENV

    ENV["os.environ<br/>进程级环境变量"] --> SNAP["常量快照<br/>import 时定死"]
    SNAP --> USE["parse / rules / store / llm<br/>只读常量，不再 getenv"]

    B -.->|文件不存在| SKIP["直接 return<br/>进程照常启动"]
```

三个来源，优先级**从上到下递减**。注意箭头方向：`.env` 是把值"补"进环境。

---

## 3. 三层优先级：`.env` 是兜底，不是源头

```python
os.environ.setdefault(key.strip(), value)
```

`setdefault` 和 `os.environ[key] = value` 的区别，是这个模块最"有观点"的地方：

| 写法 | 语义 | 结果 |
|---|---|---|
| `os.environ[key] = value` | 强制写入 | `.env` 会**覆盖** CI 注入的值 |
| `os.environ.setdefault(key, value)` | 只在缺失时写入 | CI 注入的值**永远赢** |

于是优先级变成：

```
系统 / CI / 容器注入的环境变量   >   项目根 .env   >   代码里的 default
```

**为什么这条规则值得写死？** 因为 `python-dotenv` 的默认行为其实也是 `override=False`，但它是**运行时参数**——哪天有人图省事写了 `load_dotenv(override=True)`，就会把 CI 里的真密钥干掉，换成本地 `.env` 里的测试 key。这种 bug 不报错，只会 401，然后排查半天。

把规则写进 `setdefault` 的语义里，**它就不可能被误用**。

---

## 4. 逐段拆解

### 4.1 `ROOT`：自定位，而不是 `os.getcwd()`

```python
ROOT = Path(__file__).resolve().parents[1]
```

`__file__` 是**源码文件自己的位置**，`resolve()` 展开成绝对路径（顺带解掉软链接），`parents[n]` 往上数第 n 层目录。

对比 `os.getcwd()`：后者返回**你敲命令时所在的目录**。在项目根跑、在 `leader/` 下跑、用 pytest 跑、被别的包 import——四种情况的 `cwd` 可能四个样，但 `__file__` 永远不变。

**这就是"配置与启动位置解耦"**：无论从哪启动，`ROOT` 都指向同一处。

> ⚠️ 代价见第 7.1 节：它把"文件在源码树里的层级深度"变成了隐式契约。

### 4.2 `load_env()`：一个刻意做窄的解析器

```python
def load_env(path: Path | None = None) -> None:
    env_file = path or ROOT / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        if value:
            os.environ.setdefault(key.strip(), value)
```

逐行看它处理了哪些边界情况：

| 代码 | 处理的边界情况 |
|---|---|
| `path or ROOT / ".env"` | 允许显式传入别的文件；不传就用项目根那一个 |
| `if not env_file.exists(): return` | **文件不存在不是错误**，静默跳过 |
| `if not line or line.startswith("#") or "=" not in line` | 空行、注释、格式错的行一律忽略，**不抛异常** |
| `split("=", 1)` | 限制只切一次 → **值里允许出现 `=`** |
| `.strip('"').strip("'")` | 兼容 `KEY="sk-xxx"` 和 `KEY='sk-xxx'` 两种写法 |
| `if value:` | **空值不写入** |
| `os.environ.setdefault(...)` | 不覆盖已有变量 |

### 4.3 派生常量：两条分支都得到 `Path`

```python
DATA_DIR = Path(os.getenv("LEDGER_DATA_DIR", ROOT / "data"))
```

注意这里的类型技巧：

- 环境变量**存在** → `os.getenv` 返回 `str` → `Path(str)` ✅
- 环境变量**不存在** → 返回 default（已经是个 `Path`）→ `Path(Path)` 是幂等的 ✅

两条分支都得到 `Path`，**不需要 `if/else` 判断类型**。一个小表达式把"用户输入"和"默认值"统一了。

```python
EXPIRY_WARN_DAYS = int(os.getenv("LEDGER_EXPIRY_WARN_DAYS", "60"))
```

默认值写成字符串 `"60"` 而不是 `60`，也是同一个思路：`os.getenv` 语义上**永远返回 `str`**，默认值也统一成 `str`，`int()` 就一定作用在字符串上，不会出现"有时 `int(60)`、有时 `int('60')`"的类型分支。

### 4.4 `setup_console()`：为什么它必须容错

```python
def setup_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
```

Windows 控制台默认 GBK，打印中文或生僻字会 `UnicodeEncodeError` 直接崩。放在这里 = **只要 import 就修好**，任何入口（脚本、pytest、PyCharm、被别的包 import）都不会漏。

`try/except` 不是偷懒，是必须的：`stdout` 被 pytest 捕获、被管道重定向、被 IDE 换成伪流时，`reconfigure` 可能根本不存在。**不能让"修编码"这件事本身把程序搞崩。**

### 4.5 模块末尾的两行

```python
load_env()
setup_console()
```

模块级副作用。它成立的前提是**幂等**：

- 重复 `import` 不会重复污染环境（`setdefault` 幂等）
- 重复 `reconfigure` 无害

---

## 5. 用 CI/CD 串一遍：同一份代码，三种环境

### 5.1 CI/CD 是什么

| 概念 | 全称 | 通俗理解 |
|---|---|---|
| **CI** | Continuous Integration，持续集成 | 系统自动拉起一个"虚拟工人"，帮你跑测试、查代码规范、打包 |
| **CD** | Continuous Delivery，持续交付 | 自动把代码部署到测试环境，人点一下按钮就能发到线上 |

### 5.2 关键矛盾：虚拟工人那台机器上，没有 `.env`

这是整个设计的出发点。你的 `.env` 在本地，**被 `.gitignore` 忽略，永远进不了仓库**。虚拟工人 `git clone` 下来，那台机器上根本没有这个文件。

那密钥从哪来？

> **平台在后台配置环境变量。流水线启动时，平台把它们直接注入到操作系统（进程）的环境变量里。**

于是同一个 `config.py` 要同时伺候三种完全不同的启动方式：

| 环境 | `.env` 文件 | 密钥来源 | `load_env()` 的行为 |
|---|---|---|---|
| 本地开发 | ✅ 存在 | 文件 | 读文件，`setdefault` 填入 |
| CI 流水线 | ❌ 不存在 | 平台注入 | `exists()` 为假 → **直接 return** |
| 生产容器 | ❌ 不存在 | `docker run -e` | 同上 |

**同一份代码，零改动。**

### 5.3 时序

```mermaid
sequenceDiagram
    autonumber
    participant D as 本地开发
    participant G as GitHub
    participant CI as CI 虚拟工人
    participant P as 生产 / 测试环境

    D->>G: git push
    G->>CI: 触发流水线
    Note over CI: 机器上没有 .env<br/>平台注入 DEEPSEEK_API_KEY
    CI->>CI: import leader.config.config
    Note over CI: load_env() 发现无 .env<br/>直接 return，不报错
    CI->>CI: pytest / 构建
    CI->>P: 部署
    Note over P: docker run -e DEEPSEEK_API_KEY=...
    P->>P: setdefault 不覆盖注入值
```

### 5.4 反过来看：如果这四个设计不存在，会发生什么

这张表最能说明"这段代码到底完成了什么"：

| 如果写成这样 | 后果 | 现在的写法 |
|---|---|---|
| `if not exists: raise FileNotFoundError` | CI 第一次跑就红；新人 clone 下来也跑不起来 | `return`，静默跳过 |
| `os.environ[key] = value` | 覆盖 CI 注入的真密钥，换成测试 key，报 401，排查半天 | `os.environ.setdefault` |
| `ROOT = Path.cwd()` | CI 的工作目录是 `/home/runner/work/xxx`，`data/`、`samples/` 全找不到 | `Path(__file__).resolve().parents[n]` |
| 不处理控制台编码 | Windows runner 上日志乱码，甚至直接崩 | `setup_console()` + `try/except` |

**四个设计，正好挡掉四个 CI 里最常见的坑。** 这就是它的价值——不是"能读到环境变量"，而是"在三种环境里都不会以同样的方式坏掉"。

---

## 6. 独特之处（为什么不是"随手 getenv"）

### 6.1 它是"装配层"，不是"取值函数"

如果各处随手写 `os.getenv("XXX", "默认")`：

- 配置散落在 5 个文件里，改一个变量要全局搜
- 同一个变量在两处用了不同的默认值，谁也不知道哪个对
- 测试时没法一次性替换整套配置

这里的做法是：**配置只在边界解析一次，内部全是具名常量**。下游模块只 `from leader.config.config import DB_PATH`，拿到的是已经算好的值，不是一个"待求值的表达式"。

这是依赖注入的轻量版——**在边缘把不确定的东西确定下来，内部全用确定的东西**。

### 6.2 `.env` 是兜底层，不是配置源

见第 3 节。补充一点：这条规则的**表达方式**也很讲究——它没有写成注释里的约定（"请注意不要覆盖 CI 变量"），而是写成 `setdefault` 的语义。**约定会被人忘记，语义不会。**

### 6.3 缺失即合法（fail-open）

```python
if not env_file.exists():
    return
```

没有 `.env` 不是异常，是**正常状态**。

这叫**渐进式配置**：核心路径（解析、规则、导出）不依赖任何环境变量，clone 下来就能跑；只有真正调 LLM 时才需要 `DEEPSEEK_API_KEY`。

对比那些一上来 `raise RuntimeError("缺少 .env 文件")` 的项目——新人第一步就卡住，而他其实只是想看看这个项目长什么样。

### 6.4 手写解析器的"窄"，是刻意的窄

三个细节，每一个都在挡一个真实的坑：

**① `split("=", 1)` —— 限制只切一次**

```python
key, value = line.split("=", 1)   # ✅ 值里可以有 =
key, value = line.split("=")      # ❌ 值里有两个 = 就 ValueError
```

真实场景：`DEEPSEEK_BASE_URL=https://x.com/v1?a=1&b=2`、base64 结尾的 `=` padding、JWT。换成不带 `maxsplit` 的写法，直接炸。

**② `if value:` —— 空值不写入**

`KEY=` 的语义是"**没配**"，而不是"配成空字符串"。于是：

```python
os.getenv("DEEPSEEK_BASE_URL", "")   # 拿到空 → 走 SDK 默认地址
```

把"空"和"未设置"合并成一个状态，下游少一个分支。

**③ 不做 `${VAR}` 插值、不做多行**

看起来是"功能缺失"，其实是**跨平台可预测性**的取舍。`.env` 里写 `${HOME}/data`，在 Linux 上能跑、在 Windows 上直接变成字面量目录名——这种 bug 极难排查。窄一点，行为就确定一点。

### 6.5 把"环境修复"并进配置层

`setup_console()` 完全可以放在 `main()` 里。放在这里的原因是：

**它是进程级前置条件，和"配置"同属一个阶段。** 放在配置模块，就意味着**任何入口都不会漏**——包括你没预料到的入口（比如被另一个包 import 当库用）。

`try/except: pass` 则是"**辅助功能不能影响主流程**"的体现。

### 6.6 快照语义：import 时冻结

`DATA_DIR`、`DB_PATH` 在模块加载时就求值完。运行期再改环境变量**不会生效**。

- ✅ 好处：行为确定、可测试，不用关心执行顺序
- ❌ 代价：不能热更新，改数据目录得重启进程

对 CLI 工具是正确取舍；对长驻服务就不合适（那种场景要的是"每次用时读一次"）。

### 6.7 副作用必须幂等

这是"import 就执行"能被接受的前提。`setdefault` 幂等、`reconfigure` 无害——所以 `import` 两次（比如被不同路径重复 import）不会出问题。

**有副作用的模块，必须证明自己可以重复执行。** 否则就该改成显式 `init()`。

### 6.8 `from __future__ import annotations`

```python
from __future__ import annotations
```

让 `Path | None` 这种写法在 Python 3.9 也能用（注解延迟求值，不求值就不会因为 `type | type` 在运行时炸）。

配置模块是**全项目最早被 import 的模块**，兼容性要求最高——它挂了，什么都跑不起来。

---

## 7. 代价与已知缺口

诚实记录，不是"这段代码很完美"。

### 7.1 ⚠️ `ROOT` 现在算错了（待修）

`config.py` 从 `leader/config.py` 挪到了 `leader/config/config.py`，但 `parents[1]` 没跟着改：

```
contract-ledger/
├── .env              ← 应该读这里
├── data/             ← 应该写这里
├── samples/          ← 应该读这里
└── leader/
    ├── config/
    │   └── config.py ← __file__ 在这
    └── ...
```

| 表达式 | 指向 |
|---|---|
| `parents[0]` | `leader/config/` |
| `parents[1]` | `leader/` ← **现在停在这（错）** |
| `parents[2]` | `contract-ledger/` ← **应该停在这** |

后果：`.env`、`data/`、`samples/` 全部定位到 `leader/` 下面，实际都不存在。

**修法**：`parents[1]` → `parents[2]`。

**教训**：用 `parents[n]` 定位根目录，等于把"文件在源码树里的层级深度"变成了隐式契约，挪文件时必须同步改索引。更稳的写法是往上找到带标记文件的目录（比如找 `.git` 或 `pyproject.toml`）：

```python
ROOT = next(p for p in Path(__file__).resolve().parents if (p / ".git").exists())
```

### 7.2 `int()` 是唯一"启动即崩"的点

```python
EXPIRY_WARN_DAYS = int(os.getenv("LEDGER_EXPIRY_WARN_DAYS", "60"))
```

在 `.env` 里写 `LEDGER_EXPIRY_WARN_DAYS=六十`，`import` 时直接 `ValueError`，且报错信息看不出是哪个文件哪一行。

这是 **fail-fast**（早暴露总比运行到一半才炸好），但错误信息不友好。改进方向：包一层 `try/except`，抛出带文件名的自定义异常。

### 7.3 校验还没接上

`leader/llm.py` 里定义了 `ConfigError`，但**从来没有抛出过**：

```python
class ConfigError(RuntimeError):
    pass
```

结果：缺 `DEEPSEEK_API_KEY` 时，是 SDK 抛 `AuthenticationError`，而不是"请配置 DEEPSEEK_API_KEY"。

**这是配置层目前最大的缺口**——它负责"把值装进环境"，却不负责"检查值对不对"。合理的分工是：`config.py` 在装配完成后做一次最小校验（必填项非空），失败时抛 `ConfigError`。

### 7.4 解析器不支持的语法

| 不支持 | 表现 |
|---|---|
| `export KEY=value` | key 变成 `export KEY`（带空格），静默失效 |
| 多行值（`"""..."""`） | 只取第一行 |
| `${VAR}` 插值 | 当成字面量 |
| 行尾注释 `KEY=value  # 说明` | `# 说明` 会变成值的一部分 |

如果哪天需要这些，直接换 `python-dotenv` 的 `load_dotenv()` 即可，行为兼容（记得别传 `override=True`）。

---

## 8. 上手

```bash
# 1. 复制模板
cp .env.example .env

# 2. 填入自己的 key
#    DEEPSEEK_API_KEY=sk-xxxx

# 3. 直接跑，不用改任何代码
python -m leader.pipeline
```

`.env` 已被 `.gitignore` 忽略（第 153 行），不会误提交；`.env.example` 只有占位值，可以安全提交。

### 环境变量清单

| 变量 | 必填 | 默认值 | 读取位置 | 说明 |
|---|---|---|---|---|
| `DEEPSEEK_API_KEY` | ✅ | 无 | `llm.py` | DeepSeek API 密钥 |
| `DEEPSEEK_BASE_URL` | ❌ | SDK 默认 | `llm.py` | 自定义网关地址 |
| `LEDGER_DATA_DIR` | ❌ | `<ROOT>/data` | `config.py` | 数据目录（存 `ledger.db`） |
| `LEDGER_EXPIRY_WARN_DAYS` | ❌ | `60` | `config.py` | 到期预警窗口（天） |
