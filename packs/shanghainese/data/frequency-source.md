# 上海话词频来源与选词配额

> 由 `scripts/frequency.py` 生成，`--verify` 校验。
> 规则来源：`packs/shanghainese/requirements.md` PS7、`docs/03-alignment.md` D49、
> `docs/05-constraints.md` HC-21。

## 结论

**词频源未定，`frequency_rank` 一律为 `null`。** 不伪造 rank，不拿 NGLI 权重当主词频。

## 候选来源

| id | 来源 | 许可 | 状态 | 说明 |
|---|---|---|---|---|
| `ngli-weight` | NGLI dictionary weight column | GPL-3.0 (dict file header) | rejected as primary | 371 / 46,860 rows (0.79%); 247 percent, 124 raw count; two incompatible units, so it can only break ties |
| `zaonhe-lexicon` | CjangCjengh/chinese-dialect-lexicons zaonhe.txt | unstated | reference only | no licence field; usable for cross-checking IPA, not for distributing derived ranks |
| `shanghai-resource-book` | 《中国语言资源集·上海》1000 字表 | purchased book, personal use | pending acquisition | the intended authoritative commonness source; until it is available, ranks stay null |

## 教学核心词表配额

| 目标 | 配额 | 说明 |
|---|---|---|
| 高频词 | ≥50% | 需要词频源；源未定时按可学性与场景覆盖选 |
| 场景词 | ≥30% | 6 个场景用词 |
| 音系覆盖词 | ≥20% | 只保留发音覆盖，不挤压常用词 |

- 词表规模 200–300 词。
- 单音节词 ≤40%。
- 诊断词表独立满足六层覆盖，不占教学词表配额。

## `frequency_rank` 规则

- 词频源确定前：`frequency_rank: null`，不写任何推测值。
- 词频源确定后：`frequency_rank` 非空必须同时有 `frequency_source`（HC-21）。
- rank 相同时用词长、NGLI 出现顺序稳定排序。
