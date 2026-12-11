# polylect

把「说不出」变成「说得出」的发音与表达训练系统。第一个语言包是上海话（市区中派）。

> 当前版本：`0.0.1`（开发中）。规格阶段与 P1 内容已完成；P2 测量从 F0 提取开始。
> 已有内容工具链与生成数据；Rust 内核（engine）已出现，TUI 与 Android 在后续阶段。

## 这是什么

主流语言应用以**识别**为主（看词选义、听音选图），反馈通常只有对/错。polylect 以**产出**为主：说、写、用；反馈给到「第几个单位、哪一维、往哪改、下一步练什么」。

0.0.1 的目标是上海话全链路薄纵切：L-音完整（自动诊断限 6 类错误）+ 200 个教学核心词 + 20 个固定句式 + 6 个场景，TUI 端到端可跑。

## 仓库布局（规划）

```text
scripts/                  内容工具链
tests/                    unittest
packs/shanghainese/
  data/                   脚本生成的数据
  scripts/                本 pack 专用脚本
engine/                   Rust 内核（Apache-2.0；T14 起，measurement/f0）
prosody/                  Rust 韵律生成器（Apache-2.0）
app-tui/                  Linux 终端工作坊（160×96，含麦克风练习）
app-android/              Android 练习端
```

`prosody/`、`app-android/` 尚未创建，随各自阶段加入。

## 开发

要求 Python 3.11+、PyYAML 6+。Rust 与 Android 工具链在对应阶段加入。

内容工具链（仓库根）：

```bash
python3 -m unittest discover -s tests -v
mypy scripts tests --strict
ruff check scripts tests
```

Rust 内核与终端工作坊：

```bash
cargo test --workspace
cargo clippy --workspace --all-targets -- -D warnings
cargo fmt --all -- --check
cargo run -p app-tui            # 交互练习（需要麦克风）
cargo run -p app-tui -- --fixture tests/fixtures/session.json
```

Rust 内核（仓库根）：

```bash
cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace
```

## 数据与隐私

- 0.0.1 不含神经网络、无 ASR/TTS；评分使用 DSP。
- 录音不出设备：无上传路径、无遥测、无崩溃上报。
- 生成数据来自 NGLI 等来源；参考语料不随仓库分发。

## 许可证

| 部分 | 许可 |
|---|---|
| 根目录、`app*/`、`packs/`、生成数据 | GPL-3.0-only（`LICENSE`） |
| `engine/`、`prosody/`（后续创建） | Apache-2.0（`LICENSES/Apache-2.0.txt`；目录建立时各放一份） |

`packs/shanghainese/data/` 的生成数据含 GPL-3.0 的 NGLI 派生内容，随项目整体按 GPL-3.0 分发。第三方来源与许可说明随生成数据在 P1 起补充。