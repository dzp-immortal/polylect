"""Build the fixed sentences and scenario input packs (P19).

PR17 / PS11 / PS7 rule 7:

* 20 fixed sentences across the 6 can-do scenarios. A sentence is a
  frame plus slot fills; fixed social chunks keep their own frame and
  are not stretched with fake slots.
* Every sentence names the word-list readings it uses and its
  romanisation is checked against the pinned NGLI snapshot.
* Every scenario has a short dialogue, hidden-text comprehension with
  answers, a role production task, a new response and repair
  strategies. Receptive, interaction and production evidence are
  recorded separately (never merged into the weighted rubric).
* Scenario text must stay at least 90% inside the teaching lexicon
  (PR16). Function words, numerals, measure words, modals, fixed chunks
  and proper names are declared, not silently counted as lexicon hits.

The module refuses to guess: an unknown reading, an unresolved item or
a scenario below the coverage floor fails the build.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

try:
    from scripts.dataset import SOURCES_BY_ID, locate
    from scripts.ngli import parse_file as parse_ngli
except ModuleNotFoundError:  # direct execution
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.dataset import SOURCES_BY_ID, locate
    from scripts.ngli import parse_file as parse_ngli

try:
    from opencc import OpenCC
except ImportError:  # pragma: no cover - documented env ships opencc
    OpenCC = None  # type: ignore[assignment,misc]

SCHEMA_VERSION = 1
REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "packs" / "shanghainese" / "data"
SENTENCES = DATA / "sentences.yaml"
SCENARIOS = DATA / "scenarios.yaml"
WORDLIST = DATA / "wordlist.yaml"
LEXICON = DATA / "lexicon.yaml"
COVERAGE_REPORT = (
    Path.home() / "work" / "hobby" / "language" / "polylect" / "docs" / "coverage-report.md"
)
REPORT_BEGIN = "<!-- scenario-coverage:begin -->"
REPORT_END = "<!-- scenario-coverage:end -->"

SENTENCE_COUNT = 20
SCENARIO_COUNT = 6
MIN_SENTENCES_PER_SCENARIO = 3
MIN_SLOT_VALUES = 2
MIN_COMPREHENSION = 2
MIN_BRANCHES = 2
MAX_FIXED_SENTENCES = 5
MIN_SENTENCES_WITH_ITEMS = 18
COVERAGE_FLOOR = 0.90
CYCLE_PHASES = ("rehearsal", "formal", "repair")
BRANCH_KINDS = ("opening", "new_response", "closing")
REPAIR_STRATEGIES = (
    "request_repeat",
    "confirm_key_point",
    "ask_clarify",
    "confirm_price",
    "confirm_identity",
    "confirm_direction",
    "confirm_quantity",
    "confirm_next_meeting",
)
SCENARIO_IDS = tuple(f"sc{index:04d}" for index in range(1, SCENARIO_COUNT + 1))

# Closed-class characters: they carry grammar, not lexical meaning, and
# are never expected in the teaching lexicon.
PRONOUNS = frozenset("我侬伊伲倪")
COPULA_NEGATION = frozenset("是勿弗覅")
DEMONSTRATIVES = frozenset("这个個那搿迭")
PARTICLES = frozenset("伐了啦啊噢")
QUESTION_WORDS = frozenset("啥哪")
LOCATIVES = frozenset("勒辣")
# Modal auxiliaries are a closed class in Wu as in Mandarin.
MODALS = frozenset("要会會能")
NUMERALS = frozenset("一二三四五六七八九十百千万萬兩两零")
MEASURES = frozenset("杯块塊个個只张張条條")
FUNCTION_WORDS = (
    PRONOUNS
    | COPULA_NEGATION
    | DEMONSTRATIVES
    | PARTICLES
    | QUESTION_WORDS
    | LOCATIVES
    | MODALS
    | NUMERALS
    | MEASURES
)

# Formulaic chunks: social or question routines the learner stores whole.
# PS7 rule 7 explicitly puts fixed chunks here rather than padding slots.
CHUNKS = frozenset(
    {
        "几钿",
        "请问",
        "对勿起",
        "明朝会",
        "再会",
        "慢走",
        "勿要紧",
        "侬好",
        "阿里",
    }
)
PROPER_NOUNS = frozenset({"王明", "李明"})

_PUNCTUATION = frozenset("，。！？、,.!?;；:： ")


@dataclass(frozen=True)
class SentenceSpec:
    """One sentence before ids and items are attached."""

    hanzi: str
    roman: str
    gloss: str
    frame: str
    fills: tuple[tuple[str, str], ...]
    scenario: str


@dataclass(frozen=True)
class BranchSpec:
    """One pre-recorded turn of the interlocutor."""

    id: str
    hanzi: str
    roman: str
    gloss: str
    kind: str


@dataclass(frozen=True)
class QuestionSpec:
    """One hidden-text comprehension question with its answer key."""

    id: str
    question: str
    answer: str


@dataclass(frozen=True)
class ScenarioSpec:
    """A can-do scenario with its input pack and rubric binding."""

    id: str
    name: str
    can_do: str
    transcript: tuple[tuple[str, str, str], ...]
    questions: tuple[QuestionSpec, ...]
    branches: tuple[BranchSpec, ...]
    repair_strategies: tuple[str, ...]
    exemplars: Mapping[str, str] = field(default_factory=dict)


@dataclass
class BuildResult:
    """The two documents plus the coverage statistics."""

    sentences: dict[str, Any]
    scenarios: dict[str, Any]
    stats: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class Context:
    """Everything validation needs from the other data files."""

    readings: Mapping[str, set[str]]
    wordlist: dict[str, Any]
    lexicon_words: frozenset[str]


class SentenceError(ValueError):
    """Raised when a sentence or scenario breaks its contract."""


# Frame -> slot rules. An empty tuple means a fixed social chunk.
FRAME_SLOTS: dict[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "我要{数量}{饮料}": (
        ("数量", ("一杯", "两杯", "三杯")),
        ("饮料", ("果汁", "红酒", "白酒")),
    ),
    "{饮料}几钿": (("饮料", ("果汁", "红酒", "白酒")),),
    "{数量}杯{价钱}块": (
        ("数量", ("一", "两", "三")),
        ("价钱", ("四", "五", "十")),
    ),
    "勿要，谢谢侬": (),
    "我是{名字}": (("名字", ("王明", "李明")),),
    "我是{职业}": (("职业", ("老师", "司机", "护士")),),
    "侬是{职业}伐": (("职业", ("司机", "老师", "护士")),),
    "{地方}勒阿里": (("地方", ("厕所", "车站", "公园")),),
    "{地方}勒{方位}": (
        ("地方", ("车站", "公园", "厕所")),
        ("方位", ("前边", "对面", "旁边")),
    ),
    "{地方}勒{方位}，谢谢侬": (
        ("地方", ("公园", "车站", "厕所")),
        ("方位", ("对面", "前边", "旁边")),
    ),
    "请问，{地方}勒阿里": (("地方", ("厕所", "车站", "公园")),),
    "{东西}几钿": (("东西", ("苹果", "西瓜", "面包")),),
    "我要{数量}{东西}": (
        ("数量", ("一个", "三个")),
        ("东西", ("苹果", "西瓜", "面包")),
    ),
    "{东西}{价钱}块": (
        ("东西", ("苹果", "西瓜", "面包")),
        ("价钱", ("三", "四", "十")),
    ),
    "谢谢侬": (),
    "{称呼}，对勿起": (("称呼", ("老师", "司机", "护士")),),
    "{称呼}，麻烦侬": (("称呼", ("老师", "司机", "护士")),),
    "明朝会": (),
    "{称呼}慢走": (("称呼", ("侬", "老师")),),
    "{称呼}，再会": (("称呼", ("老师", "司机")),),
}

SENTENCE_SPECS: tuple[SentenceSpec, ...] = (
    SentenceSpec(
        '我要一杯果汁',
        'ngu iau iq pe ku tseq',
        '我想点一杯果汁',
        '我要{数量}{饮料}',
        (('数量', '一杯'), ('饮料', '果汁')),
        'sc0001',
    ),
    SentenceSpec(
        '果汁几钿',
        'ku tseq ci di',
        '果汁多少钱',
        '{饮料}几钿',
        (('饮料', '果汁'),),
        'sc0001',
    ),
    SentenceSpec(
        '一杯四块',
        'iq pe sy khue',
        '一杯四块',
        '{数量}杯{价钱}块',
        (('数量', '一'), ('价钱', '四')),
        'sc0001',
    ),
    SentenceSpec(
        '勿要，谢谢侬',
        'veq iau, zia zia non',
        '不用了，谢谢',
        '勿要，谢谢侬',
        (),
        'sc0001',
    ),
    SentenceSpec(
        '我是王明',
        'ngu zy waon min',
        '我叫王明',
        '我是{名字}',
        (('名字', '王明'),),
        'sc0002',
    ),
    SentenceSpec(
        '我是老师',
        'ngu zy lau sy',
        '我是老师',
        '我是{职业}',
        (('职业', '老师'),),
        'sc0002',
    ),
    SentenceSpec(
        '侬是司机伐',
        'non zy sy ci vaq',
        '你是司机吗',
        '侬是{职业}伐',
        (('职业', '司机'),),
        'sc0002',
    ),
    SentenceSpec(
        '厕所勒阿里',
        'tshy su leq a li',
        '厕所在哪里',
        '{地方}勒阿里',
        (('地方', '厕所'),),
        'sc0003',
    ),
    SentenceSpec(
        '车站勒前边',
        'tsho ze leq zi pi',
        '车站在前边',
        '{地方}勒{方位}',
        (('地方', '车站'), ('方位', '前边')),
        'sc0003',
    ),
    SentenceSpec(
        '公园勒对面，谢谢侬',
        'kon yoe leq te mi, zia zia non',
        '公园在对面，谢谢',
        '{地方}勒{方位}，谢谢侬',
        (('地方', '公园'), ('方位', '对面')),
        'sc0003',
    ),
    SentenceSpec(
        '请问，厕所勒阿里',
        'tshin ven, tshy su leq a li',
        '请问，厕所在哪里',
        '请问，{地方}勒阿里',
        (('地方', '厕所'),),
        'sc0003',
    ),
    SentenceSpec(
        '苹果几钿',
        'bin ku ci di',
        '苹果多少钱',
        '{东西}几钿',
        (('东西', '苹果'),),
        'sc0004',
    ),
    SentenceSpec(
        '我要三个苹果',
        'ngu iau se ku bin ku',
        '我要三个苹果',
        '我要{数量}{东西}',
        (('数量', '三个'), ('东西', '苹果')),
        'sc0004',
    ),
    SentenceSpec(
        '苹果三块',
        'bin ku se khue',
        '苹果三块',
        '{东西}{价钱}块',
        (('东西', '苹果'), ('价钱', '三')),
        'sc0004',
    ),
    SentenceSpec(
        '谢谢侬',
        'zia zia non',
        '谢谢你',
        '谢谢侬',
        (),
        'sc0005',
    ),
    SentenceSpec(
        '老师，对勿起',
        'lau sy, te veq chi',
        '老师，对不起',
        '{称呼}，对勿起',
        (('称呼', '老师'),),
        'sc0005',
    ),
    SentenceSpec(
        '老师，麻烦侬',
        'lau sy, mo ve non',
        '老师，麻烦你',
        '{称呼}，麻烦侬',
        (('称呼', '老师'),),
        'sc0005',
    ),
    SentenceSpec(
        '明朝会',
        'min tsau we',
        '明天见',
        '明朝会',
        (),
        'sc0006',
    ),
    SentenceSpec(
        '侬慢走',
        'non me tseu',
        '你慢走',
        '{称呼}慢走',
        (('称呼', '侬'),),
        'sc0006',
    ),
    SentenceSpec(
        '老师，再会',
        'lau sy, tse we',
        '老师，再见',
        '{称呼}，再会',
        (('称呼', '老师'),),
        'sc0006',
    ),
)

SCENARIO_SPECS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        "sc0001",
        "点饮料",
        "能点一杯饮料并确认价格",
        (
            ("对方", "侬好", "non hau"),
            ("学习者", "我要一杯果汁", "ngu iau iq pe ku tseq"),
            ("对方", "一杯四块", "iq pe sy khue"),
            ("学习者", "谢谢侬", "zia zia non"),
        ),
        (
            QuestionSpec("cq-sc0001-01", "学习者要点啥？", "一杯果汁"),
            QuestionSpec("cq-sc0001-02", "一杯几钿？", "四块"),
        ),
        (
            BranchSpec("turn-sc0001-01", "侬要啥", "non iau sa", "你要什么", "opening"),
            BranchSpec("turn-sc0001-02", "一杯四块", "iq pe sy khue", "一杯四块", "new_response"),
        ),
        ("request_repeat", "confirm_price"),
        {
            "action": "点一杯果汁",
            "followup": "听到「一杯四块」后确认价格",
            "target": "我要一杯果汁",
            "polite": "点单前先回应「侬好」",
        },
    ),
    ScenarioSpec(
        "sc0002",
        "自我介绍",
        "能说名字和职业，并询问对方",
        (
            ("对方", "侬好", "non hau"),
            ("学习者", "我是王明", "ngu zy waon min"),
            ("对方", "伊是老师", "i zy lau sy"),
            ("学习者", "勿是，我是司机", "veq zy, ngu zy sy ci"),
        ),
        (
            QuestionSpec("cq-sc0002-01", "学习者叫啥名字？", "王明"),
            QuestionSpec("cq-sc0002-02", "学习者做啥工作？", "司机"),
        ),
        (
            BranchSpec("turn-sc0002-01", "侬好", "non hau", "你好", "opening"),
            BranchSpec("turn-sc0002-02", "伊是老师", "i zy lau sy", "他是老师", "new_response"),
        ),
        ("confirm_identity", "ask_clarify"),
        {
            "action": "说出名字和职业",
            "followup": "对方认错职业时用「勿是」更正",
            "target": "我是王明",
            "polite": "先回应「侬好」再介绍自己",
        },
    ),
    ScenarioSpec(
        "sc0003",
        "问路",
        "能问「X 在哪」并听懂方向",
        (
            ("学习者", "请问，厕所勒阿里", "tshin ven, tshy su leq a li"),
            ("对方", "勒前边", "leq zi pi"),
            ("学习者", "谢谢侬", "zia zia non"),
            ("对方", "勿要紧", "veq iau cin"),
        ),
        (
            QuestionSpec("cq-sc0003-01", "厕所在哪里？", "前边"),
            QuestionSpec("cq-sc0003-02", "对方说「勿要紧」是啥意思？", "不用谢"),
        ),
        (
            BranchSpec("turn-sc0003-01", "勒前边", "leq zi pi", "在前边", "new_response"),
            BranchSpec("turn-sc0003-02", "勿要紧", "veq iau cin", "没关系", "closing"),
        ),
        ("request_repeat", "confirm_key_point"),
        {
            "action": "问厕所并听懂方位",
            "followup": "对方只说「勒前边」时复述方位确认",
            "target": "请问，厕所勒阿里",
            "polite": "问路前加「请问」",
        },
    ),
    ScenarioSpec(
        "sc0004",
        "买东西",
        "能问价、说数量并道谢",
        (
            ("对方", "侬要啥", "non iau sa"),
            ("学习者", "苹果几钿", "bin ku ci di"),
            ("对方", "苹果三块", "bin ku se khue"),
            ("学习者", "我要三个苹果，谢谢侬", "ngu iau se ku bin ku, zia zia non"),
        ),
        (
            QuestionSpec("cq-sc0004-01", "苹果几钿？", "三块"),
            QuestionSpec("cq-sc0004-02", "学习者买了几个苹果？", "三个"),
        ),
        (
            BranchSpec("turn-sc0004-01", "侬要啥", "non iau sa", "你要什么", "opening"),
            BranchSpec("turn-sc0004-02", "苹果三块", "bin ku se khue", "苹果三块", "new_response"),
        ),
        ("confirm_price", "confirm_quantity"),
        {
            "action": "问苹果价并买三个",
            "followup": "对方报价后说出数量",
            "target": "苹果几钿",
            "polite": "买完说「谢谢侬」",
        },
    ),
    ScenarioSpec(
        "sc0005",
        "道谢道歉",
        "能在合适场合说谢谢、对勿起",
        (
            ("学习者", "老师，对勿起", "lau sy, te veq chi"),
            ("对方", "勿要紧", "veq iau cin"),
            ("学习者", "谢谢侬", "zia zia non"),
            ("对方", "勿客气", "veq khaq chi"),
        ),
        (
            QuestionSpec("cq-sc0005-01", "学习者为啥说「对勿起」？", "迟到了"),
            QuestionSpec("cq-sc0005-02", "老师接受道歉了吗？", "接受了"),
        ),
        (
            BranchSpec("turn-sc0005-01", "勿要紧", "veq iau cin", "没关系", "new_response"),
            BranchSpec("turn-sc0005-02", "勿客气", "veq khaq chi", "不客气", "closing"),
        ),
        ("request_repeat", "ask_clarify"),
        {
            "action": "向老师道歉",
            "followup": "对方说「勿要紧」后再道谢",
            "target": "老师，对勿起",
            "polite": "道歉时带称呼",
        },
    ),
    ScenarioSpec(
        "sc0006",
        "说再见",
        "能约定下次见面并道别",
        (
            ("学习者", "老师，再会", "lau sy, tse we"),
            ("对方", "侬慢走", "non me tseu"),
            ("学习者", "明朝会", "min tsau we"),
            ("对方", "明朝会", "min tsau we"),
        ),
        (
            QuestionSpec("cq-sc0006-01", "约好啥辰光再见面？", "明朝"),
            QuestionSpec("cq-sc0006-02", "对方说「侬慢走」是啥意思？", "走好，别着急"),
        ),
        (
            BranchSpec("turn-sc0006-01", "侬慢走", "non me tseu", "你慢走", "new_response"),
            BranchSpec("turn-sc0006-02", "明朝会", "min tsau we", "明天见", "closing"),
        ),
        ("confirm_next_meeting", "request_repeat"),
        {
            "action": "道别并约定明天见",
            "followup": "对方说「侬慢走」后回应「明朝会」",
            "target": "老师，再会",
            "polite": "道别时带称呼",
        },
    ),
)

SCENARIO_RUBRIC: tuple[tuple[str, float], ...] = (
    ("task_completion", 0.4),
    ("production_intelligibility", 0.3),
    ("fluency", 0.2),
    ("politeness", 0.1),
)

_TONE_KEYS = ("tone5", "structure")


def clean_hanzi(hanzi: str) -> str:
    """Drop punctuation and spaces, keeping only spoken characters."""
    return "".join(char for char in hanzi if char not in _PUNCTUATION)


def clean_roman(roman: str) -> str:
    """Normalise a romanisation to single-space separated tokens."""
    cleaned = roman.replace(",", " ").replace("，", " ")
    return " ".join(token for token in cleaned.split() if token.strip("。；;：:!?！？"))


@lru_cache(maxsize=1)
def _converter() -> Any:
    if OpenCC is None:  # pragma: no cover - env ships opencc
        raise SentenceError("opencc is required to key readings by traditional hanzi")
    return OpenCC("s2t")


def to_traditional(hanzi: str) -> str:
    """Convert the spoken characters to the traditional forms NGLI keys on."""
    converted: str = _converter().convert(clean_hanzi(hanzi))
    return converted


def _load_lexicon_words(path: Path) -> frozenset[str]:
    if not path.exists():
        return frozenset()
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return frozenset(str(entry["hanzi"]) for entry in data.get("entries", []))


def _load_wordlist(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data


def _readings(dictionary: Any) -> dict[str, set[str]]:
    table: dict[str, set[str]] = {}
    for entry in dictionary.singles:
        table.setdefault(entry.hanzi, set()).add(entry.spelling)
    return table


def _single_items(wordlist: Mapping[str, Any]) -> dict[str, str]:
    """First single-character entry id per traditional hanzi."""
    table: dict[str, str] = {}
    for entry in wordlist.get("entries", []):
        if entry.get("structure") != "syllable":
            continue
        table.setdefault(str(entry["hanzi_trad"]), str(entry["id"]))
    return table


def _items_for(hanzi: str, item_index: Mapping[str, str]) -> list[str]:
    found: list[str] = []
    for char in to_traditional(hanzi):
        item = item_index.get(char)
        if item is not None and item not in found:
            found.append(item)
    return found


def _tokenize(text: str, lexicon: frozenset[str]) -> list[tuple[str, str]]:
    """Greedy longest-match tokenisation with explicit token classes."""
    tokens: list[tuple[str, str]] = []
    position = 0
    clean = clean_hanzi(text)
    while position < len(clean):
        matched = _match(clean, position, lexicon)
        if matched is not None:
            tokens.append(matched)
            position += len(matched[0])
        else:
            tokens.append((clean[position], "other"))
            position += 1
    return tokens


def _match(clean: str, position: int, lexicon: frozenset[str]) -> tuple[str, str] | None:
    for length in (3, 2):
        candidate = clean[position : position + length]
        if len(candidate) == length:
            kind = _classify_token(candidate, lexicon)
            if kind is not None:
                return candidate, kind
    char = clean[position]
    if char in FUNCTION_WORDS:
        return char, "function"
    return None


def _classify_token(candidate: str, lexicon: frozenset[str]) -> str | None:
    if candidate in lexicon:
        return "lexicon"
    if candidate in CHUNKS:
        return "chunk"
    if candidate in PROPER_NOUNS:
        return "proper"
    return None


def tokenize(text: str, lexicon: frozenset[str] = frozenset()) -> list[tuple[str, str]]:
    """Public tokeniser; pass the lexicon to tag open-class words."""
    return _tokenize(text, lexicon)


def coverage(result: BuildResult, context: Context) -> list[dict[str, Any]]:
    """Per-scenario lexicon coverage over every spoken line."""
    sentences = {sentence["id"]: sentence for sentence in result.sentences["sentences"]}
    stats: list[dict[str, Any]] = []
    for scenario in result.scenarios["scenarios"]:
        texts = [
            sentences[sentence_id]["hanzi"]
            for sentence_id in scenario["sentences"]
            if sentence_id in sentences
        ]
        texts.extend(turn["hanzi"] for turn in scenario["input_pack"]["transcript"])
        texts.extend(branch["hanzi"] for branch in scenario["branches"])
        hits = 0
        unmatched: list[str] = []
        for text in texts:
            for token, kind in _tokenize(text, context.lexicon_words):
                if kind in {"lexicon", "chunk", "proper", "function"}:
                    hits += 0 if kind != "lexicon" else 1
                else:
                    unmatched.append(token)
        open_hits = hits
        denominator = open_hits + len(unmatched)
        ratio = 1.0 if denominator == 0 else open_hits / denominator
        stats.append(
            {
                "scenario": scenario["id"],
                "lexicon_hits": open_hits,
                "open_misses": len(unmatched),
                "unmatched": unmatched,
                "content_ratio": round(ratio, 4),
            }
        )
    return stats


def _slot_document(
    spec: SentenceSpec,
) -> tuple[list[dict[str, Any]], list[str]]:
    rules = FRAME_SLOTS.get(spec.frame)
    errors: list[str] = []
    if rules is None:
        return [], [f"frame {spec.frame!r} is not registered"]
    fills = dict(spec.fills)
    if not rules:
        if fills:
            errors.append(f"fixed frame {spec.frame!r} must not carry fills")
        return [], errors
    if set(fills) != {name for name, _ in rules}:
        errors.append(f"frame {spec.frame!r} fills {sorted(fills)} do not match slots")
    slots: list[dict[str, Any]] = []
    for name, values in rules:
        value = fills.get(name)
        if value is not None and value not in values:
            errors.append(f"frame {spec.frame!r} slot {name!r} value {value!r} outside domain")
        slots.append({"name": name, "values": list(values)})
    return slots, errors


def _sentence_document(
    index: int, spec: SentenceSpec, item_index: Mapping[str, str]
) -> tuple[dict[str, Any], list[str]]:
    slots, errors = _slot_document(spec)
    items = _items_for(spec.hanzi, item_index)
    document = {
        "id": f"s{index:04d}",
        "hanzi": spec.hanzi,
        "hanzi_trad": to_traditional(spec.hanzi),
        "roman": clean_roman(spec.roman),
        "gloss": spec.gloss,
        "frame": spec.frame,
        "fills": dict(spec.fills),
        "slots": slots,
        "scenario": spec.scenario,
        "items": items,
        "audio": None,
    }
    rendered = spec.frame.format(**dict(spec.fills))
    if rendered != spec.hanzi:
        errors.append(f"frame {spec.frame!r} renders {rendered!r}, not {spec.hanzi!r}")
    return document, errors


def _scenario_document(
    spec: ScenarioSpec, sentence_ids: list[str]
) -> dict[str, Any]:
    return {
        "id": spec.id,
        "name": spec.name,
        "can_do": spec.can_do,
        "sentences": sentence_ids,
        "input_pack": {
            "dialogue_audio": None,
            "transcript": [
                {"speaker": speaker, "hanzi": hanzi, "roman": clean_roman(roman)}
                for speaker, hanzi, roman in spec.transcript
            ],
            "comprehension_questions": [question.id for question in spec.questions],
            "response_branches": [branch.id for branch in spec.branches],
            "repair_strategies": list(spec.repair_strategies),
        },
        "comprehension_answers": [
            {"id": question.id, "question": question.question, "answer": question.answer}
            for question in spec.questions
        ],
        "branches": [
            {
                "id": branch.id,
                "hanzi": branch.hanzi,
                "roman": clean_roman(branch.roman),
                "gloss": branch.gloss,
                "kind": branch.kind,
            }
            for branch in spec.branches
        ],
        "evaluation_conditions": {
            "speaker_familiarity": "familiar | unfamiliar",
            "speech_rate": "normal | slowed",
            "max_replays": 1,
            "preparation_ms": 0,
            "support_visible": False,
            "note": "输入理解与延迟测试均在无字幕、无示范条件下进行；条件逐次记录。",
        },
        "evidence_split": {
            "receptive": "Comprehend：无字幕首答 + 揭示核对",
            "interaction": "RepairRespond：新回应与修复分支",
            "production": "ScenarioTask：角色产出，人工 rubric",
            "note": "三类证据分开保存，不加权合成一个分数。",
        },
        "cycles": [
            {"phase": "rehearsal", "note": "带示范排练，允许提示"},
            {"phase": "formal", "note": "撤支架正式任务，换新回应"},
            {"phase": "repair", "note": "对方追问或误解后完成修复"},
        ],
        "rubric": [
            {"dimension": dimension, "weight": weight} for dimension, weight in SCENARIO_RUBRIC
        ],
        "exemplar_context": dict(spec.exemplars),
    }


def _build_documents(
    specs: Sequence[SentenceSpec],
    scenarios: Sequence[ScenarioSpec],
    item_index: Mapping[str, str],
) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    errors: list[str] = []
    sentences: list[dict[str, Any]] = []
    by_scenario: dict[str, list[str]] = {}
    for index, spec in enumerate(specs, start=1):
        document, problems = _sentence_document(index, spec, item_index)
        errors.extend(problems)
        sentences.append(document)
        by_scenario.setdefault(spec.scenario, []).append(document["id"])
    scenario_documents = [
        _scenario_document(spec, by_scenario.get(spec.id, [])) for spec in scenarios
    ]
    return (
        {
            "schema_version": SCHEMA_VERSION,
            "generated_by": "scripts/sentences.py",
            "sentences": sentences,
        },
        {
            "schema_version": SCHEMA_VERSION,
            "generated_by": "scripts/sentences.py",
            "scenarios": scenario_documents,
        },
        errors,
    )


def build_from_reference(reference: Path | None = None, cache: Path | None = None) -> BuildResult:
    path, _ = locate(SOURCES_BY_ID["ngli"], reference=reference, cache=cache)
    dictionary = parse_ngli(path)
    context = Context(
        readings=_readings(dictionary),
        wordlist=_load_wordlist(WORDLIST),
        lexicon_words=_load_lexicon_words(LEXICON),
    )
    return build(context)


def build(context: Context) -> BuildResult:
    sentences, scenarios, errors = _build_documents(
        SENTENCE_SPECS, SCENARIO_SPECS, _single_items(context.wordlist)
    )
    result = BuildResult(sentences=sentences, scenarios=scenarios)
    errors.extend(validate(result, context))
    if errors:
        raise SentenceError("; ".join(errors))
    result.stats = coverage(result, context)
    return result


def _validate_readings(
    text: str, roman: str, readings: Mapping[str, set[str]], label: str
) -> list[str]:
    hanzi = to_traditional(text)
    tokens = clean_roman(roman).split()
    if len(tokens) != len(hanzi):
        return [f"{label}: roman has {len(tokens)} tokens for {len(hanzi)} characters"]
    errors: list[str] = []
    for char, token in zip(hanzi, tokens, strict=True):
        if token not in readings.get(char, set()):
            errors.append(f"{label}: {token!r} is not an NGLI reading of {char!r}")
    return errors


def _validate_sentences(
    document: dict[str, Any], context: Context, errors: list[str]
) -> None:
    sentences = document.get("sentences")
    if document.get("schema_version") != SCHEMA_VERSION:
        errors.append("sentences: schema_version must be 1")
    if not isinstance(sentences, list):
        errors.append("sentences: missing list")
        return
    if len(sentences) != SENTENCE_COUNT:
        errors.append(f"sentences: expected {SENTENCE_COUNT}, got {len(sentences)}")
    seen: set[str] = set()
    fixed = 0
    per_scenario: dict[str, int] = {}
    for index, sentence in enumerate(sentences, start=1):
        sentence_id = str(sentence.get("id", ""))
        if sentence_id != f"s{index:04d}":
            errors.append(f"{sentence_id}: id is not sequential s{index:04d}")
        if sentence_id in seen:
            errors.append(f"{sentence_id}: duplicate sentence id")
        seen.add(sentence_id)
        scenario = str(sentence.get("scenario", ""))
        if scenario not in SCENARIO_IDS:
            errors.append(f"{sentence_id}: unknown scenario {scenario!r}")
        per_scenario[scenario] = per_scenario.get(scenario, 0) + 1
        if _validate_frame(sentence, sentence_id, context, errors):
            fixed += 1
    if fixed > MAX_FIXED_SENTENCES:
        errors.append(f"sentences: {fixed} fixed chunks exceed {MAX_FIXED_SENTENCES}")
    for scenario in SCENARIO_IDS:
        count = per_scenario.get(scenario, 0)
        if count < MIN_SENTENCES_PER_SCENARIO:
            errors.append(f"sentences: scenario {scenario} has only {count} sentences")


def _validate_frame(
    sentence: dict[str, Any], sentence_id: str, context: Context, errors: list[str]
) -> bool:
    """Validate one sentence; returns True when it is a fixed chunk."""
    frame = str(sentence.get("frame", ""))
    if frame not in FRAME_SLOTS:
        errors.append(f"{sentence_id}: frame {frame!r} is not registered")
        return False
    fixed = not FRAME_SLOTS[frame]
    fills = sentence.get("fills") or {}
    try:
        rendered = frame.format(**fills)
    except (KeyError, IndexError) as error:
        errors.append(f"{sentence_id}: frame render failed: {error}")
        return fixed
    if rendered != sentence.get("hanzi"):
        errors.append(f"{sentence_id}: frame does not render the hanzi")
    errors.extend(
        _validate_readings(
            str(sentence.get("hanzi", "")),
            str(sentence.get("roman", "")),
            context.readings,
            sentence_id,
        )
    )
    return fixed


def _validate_items(
    sentences: list[dict[str, Any]], wordlist: Mapping[str, Any], errors: list[str]
) -> None:
    ids = {str(entry.get("id")) for entry in wordlist.get("entries", [])}
    with_items = 0
    for sentence in sentences:
        items = sentence.get("items")
        if not isinstance(items, list):
            errors.append(f"{sentence.get('id')}: items must be a list")
            continue
        if items:
            with_items += 1
        for item in items:
            if item not in ids:
                errors.append(f"{sentence.get('id')}: item {item!r} does not resolve")
    if with_items < MIN_SENTENCES_WITH_ITEMS:
        errors.append(
            f"sentences: only {with_items} reference word-list readings "
            f"(minimum {MIN_SENTENCES_WITH_ITEMS})"
        )


def _validate_scenarios(
    document: dict[str, Any], sentence_ids: set[str], context: Context, errors: list[str]
) -> None:
    scenarios = document.get("scenarios")
    if document.get("schema_version") != SCHEMA_VERSION:
        errors.append("scenarios: schema_version must be 1")
    if not isinstance(scenarios, list):
        errors.append("scenarios: missing list")
        return
    if len(scenarios) != SCENARIO_COUNT:
        errors.append(f"scenarios: expected {SCENARIO_COUNT}, got {len(scenarios)}")
    for index, scenario in enumerate(scenarios, start=1):
        scenario_id = str(scenario.get("id", ""))
        if scenario_id != f"sc{index:04d}":
            errors.append(f"{scenario_id}: id is not sequential sc{index:04d}")
        refs = scenario.get("sentences") or []
        if len(refs) < MIN_SENTENCES_PER_SCENARIO:
            errors.append(f"{scenario_id}: fewer than {MIN_SENTENCES_PER_SCENARIO} sentences")
        for sentence_id in refs:
            if sentence_id not in sentence_ids:
                errors.append(f"{scenario_id}: unknown sentence {sentence_id!r}")
        _validate_input_pack(scenario, errors)
        _validate_transcript(scenario, context, errors)
        _validate_branches(scenario, context, errors)
        _validate_evidence_split(scenario, errors)
        _validate_cycles(scenario, errors)


def _validate_input_pack(scenario: dict[str, Any], errors: list[str]) -> None:
    scenario_id = str(scenario.get("id", ""))
    pack = scenario.get("input_pack") or {}
    questions = pack.get("comprehension_questions") or []
    if len(questions) < MIN_COMPREHENSION:
        errors.append(f"{scenario_id}: fewer than {MIN_COMPREHENSION} comprehension questions")
    answers = {item["id"]: item for item in scenario.get("comprehension_answers") or []}
    for question_id in questions:
        answer = answers.get(question_id)
        if answer is None:
            errors.append(f"{scenario_id}: missing answer for {question_id!r}")
        elif not answer.get("question") or not answer.get("answer"):
            errors.append(f"{scenario_id}: empty question or answer for {question_id!r}")
    branches = pack.get("response_branches") or []
    if len(branches) < MIN_BRANCHES:
        errors.append(f"{scenario_id}: fewer than {MIN_BRANCHES} response branches")
    if not pack.get("repair_strategies"):
        errors.append(f"{scenario_id}: no repair strategies")
    for strategy in pack.get("repair_strategies") or []:
        if strategy not in REPAIR_STRATEGIES:
            errors.append(f"{scenario_id}: unknown repair strategy {strategy!r}")
    if pack.get("dialogue_audio") is not None:
        errors.append(f"{scenario_id}: dialogue audio is not recorded yet; must stay null")


def _validate_transcript(
    scenario: dict[str, Any], context: Context, errors: list[str]
) -> None:
    scenario_id = str(scenario.get("id", ""))
    transcript = (scenario.get("input_pack") or {}).get("transcript") or []
    if not transcript:
        errors.append(f"{scenario_id}: empty transcript")
    for turn in transcript:
        label = f"{scenario_id}/transcript"
        if not turn.get("speaker"):
            errors.append(f"{label}: missing speaker")
        errors.extend(
            _validate_readings(str(turn.get("hanzi", "")), str(turn.get("roman", "")),
                               context.readings, label)
        )


def _validate_branches(
    scenario: dict[str, Any], context: Context, errors: list[str]
) -> None:
    scenario_id = str(scenario.get("id", ""))
    declared = set((scenario.get("input_pack") or {}).get("response_branches") or [])
    branches = {branch["id"]: branch for branch in scenario.get("branches") or []}
    kinds = set()
    for branch_id in declared:
        branch = branches.get(branch_id)
        if branch is None:
            errors.append(f"{scenario_id}: missing branch {branch_id!r}")
            continue
        kinds.add(branch.get("kind"))
        errors.extend(
            _validate_readings(
                str(branch.get("hanzi", "")), str(branch.get("roman", "")),
                context.readings, f"{scenario_id}/{branch_id}",
            )
        )
    if "new_response" not in kinds:
        errors.append(f"{scenario_id}: no new_response branch")
    if kinds - set(BRANCH_KINDS):
        errors.append(f"{scenario_id}: unknown branch kinds {sorted(kinds - set(BRANCH_KINDS))}")


def _validate_evidence_split(scenario: dict[str, Any], errors: list[str]) -> None:
    scenario_id = str(scenario.get("id", ""))
    split = scenario.get("evidence_split") or {}
    for key in ("receptive", "interaction", "production"):
        if not split.get(key):
            errors.append(f"{scenario_id}: evidence_split missing {key}")
    if split.get("receptive") == split.get("interaction"):
        errors.append(f"{scenario_id}: receptive and interaction evidence are not separate")


def _validate_cycles(scenario: dict[str, Any], errors: list[str]) -> None:
    scenario_id = str(scenario.get("id", ""))
    phases = tuple(cycle.get("phase") for cycle in scenario.get("cycles") or [])
    if phases != CYCLE_PHASES:
        errors.append(f"{scenario_id}: cycles must be {CYCLE_PHASES}, got {phases}")


def validate(result: BuildResult, context: Context) -> list[str]:
    """Return contract violations; an empty list means valid."""
    errors: list[str] = []
    _validate_sentences(result.sentences, context, errors)
    sentences = result.sentences.get("sentences") or []
    _validate_items(sentences, context.wordlist, errors)
    _validate_scenarios(
        result.scenarios, {str(sentence["id"]) for sentence in sentences}, context, errors
    )
    errors.extend(_validate_coverage(result, context))
    return errors


def _validate_coverage(result: BuildResult, context: Context) -> list[str]:
    stats = coverage(result, context)
    errors: list[str] = []
    for item in stats:
        if item["unmatched"]:
            errors.append(
                f"coverage: {item['scenario']} has open-class misses {item['unmatched']}"
            )
        if item["content_ratio"] < COVERAGE_FLOOR:
            errors.append(
                f"coverage: {item['scenario']} at {item['content_ratio']} < {COVERAGE_FLOOR}"
            )
    return errors


def _manifest(result: BuildResult) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_by": "scripts/sentences.py",
        "sentences": result.sentences["sentences"],
        "scenarios": result.scenarios["scenarios"],
    }


def write(document: Mapping[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(dict(document), allow_unicode=True, sort_keys=True), encoding="utf-8"
    )


def write_all(
    result: BuildResult,
    sentences: Path = SENTENCES,
    scenarios: Path = SCENARIOS,
) -> None:
    write(result.sentences, sentences)
    write(result.scenarios, scenarios)


def annotate_report(result: BuildResult, path: Path = COVERAGE_REPORT) -> bool:
    """Append the scenario coverage table to the coverage report (evidence)."""
    if not path.exists():
        return False
    lines = [
        REPORT_BEGIN,
        "",
        "## 句式与场景覆盖（P19）",
        "",
        f"> 由 `scripts/sentences.py` 追加；{len(result.sentences['sentences'])} 个句式 / "
        f"{len(result.scenarios['scenarios'])} 个场景。",
        "",
        "| 场景 | 教学词命中 | 开放类未命中 | 文本覆盖率 |",
        "|---|---|---|---|",
    ]
    for item in result.stats:
        ratio = f"{item['content_ratio'] * 100:.1f}%"
        lines.append(
            f"| {item['scenario']} | {item['lexicon_hits']} | {item['open_misses']} | {ratio} |"
        )
    lines.extend(
        [
            "",
            "**口径**：功能词（代词、系词、否定、指示、助词、疑问词、方位词、情态动词、"
            "数词、量词）、固定语块（几钿、请问、对勿起、明朝会、再会、慢走、勿要紧、"
            "侬好、阿里）与专名（王明、李明）不计入开放类分母；其余开放类词必须命中"
            "教学词表。",
            "",
            "**缺口**（逐条记录，不隐藏）",
            "",
            "- 场景名由「点咖啡」改为「点饮料」：`咖啡`的读音与声调在固定数据中不唯一"
            "（咖 ka/kha 无廣韻记录），不能伪造；可点饮品限于教学词表中的果汁、红酒、白酒。",
            "- 「自我介绍」的 can-do 收窄为「名字和职业」：`来自哪里`（来自/哪里）"
            "与 `人` 的读音不唯一或不在教学词表，待下一轮词表扩充再补。",
            "- 对话音频为 `null`：0.0.0 尚无真人录音，按 P16 的降级方案不伪造音频。",
            "- 首场景 7 天人工纸面 pilot 未执行：需真人学习者，agent 不伪造结果。",
            "",
            REPORT_END,
            "",
        ]
    )
    block = "\n".join(lines)
    text = path.read_text(encoding="utf-8")
    if REPORT_BEGIN in text and REPORT_END in text:
        head, _, rest = text.partition(REPORT_BEGIN)
        _, _, tail = rest.partition(REPORT_END)
        text = head + block + tail.lstrip("\n")
    else:
        text = text.rstrip("\n") + "\n\n" + block
    path.write_text(text, encoding="utf-8")
    return True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--sentences", type=Path, default=SENTENCES)
    parser.add_argument("--scenarios", type=Path, default=SCENARIOS)
    parser.add_argument("--wordlist", type=Path, default=WORDLIST)
    parser.add_argument("--lexicon", type=Path, default=LEXICON)
    parser.add_argument("--report", type=Path, default=COVERAGE_REPORT)
    parser.add_argument("--reference-dir", type=Path, default=None)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    reference = args.reference_dir
    if reference is None and os.environ.get("POLYLECT_REF"):
        reference = Path(os.environ["POLYLECT_REF"]).expanduser()
    try:
        result = build_from_reference(reference=reference)
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.check:
        total_hits = sum(item["lexicon_hits"] for item in result.stats)
        print(
            f"ok: {len(result.sentences['sentences'])} sentences, "
            f"{len(result.scenarios['scenarios'])} scenarios, "
            f"{total_hits} lexicon hits, 0 open-class misses"
        )
        return 0
    write_all(result, args.sentences, args.scenarios)
    annotate_report(result, args.report)
    print(f"ok: wrote {args.sentences} and {args.scenarios}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
