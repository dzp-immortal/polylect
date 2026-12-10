"""Curated teaching vocabulary and its pronunciation resolution (P14).

The teaching lexicon is curated content, not a frequency list: the
frequency source is still undecided (P17), so every ``frequency_rank``
stays null. The table below names the word, its part of speech, the
scenario it serves and a one-sentence Chinese gloss.

Resolution rules (documented in the P14 evidence log):

* The word's characters must appear in the pinned NGLI dictionary with
  a spacing that splits into exactly one syllable per character.
* Every character must have exactly one eight-tone class after
  narrowing Guangyun's readings with the derived five-tone digits from
  ``qieyun_zaonhe`` (the same intersection rule as P03's cross-check).
  A character with two surviving tone classes is ambiguous and the
  word is dropped rather than guessed.
* Items are reading entries, keyed by ``(traditional hanzi, spelling)``;
  a word references the entries of its characters.

Words that cannot resolve are reported, never silently guessed.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

try:
    from opencc import OpenCC
except ImportError:  # pragma: no cover - documented env ships opencc
    OpenCC = None  # type: ignore[assignment,misc]

try:
    from scripts.qieyun import TO_TONE5, TONE8
except ModuleNotFoundError:  # direct execution
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.qieyun import TO_TONE5, TONE8

# Middle Chinese tone names use Chinese characters; the word list uses
# the ASCII enum. Convert at this boundary.
NAME_TO_TONE8 = dict(zip(TONE8, (
    "YinPing", "YangPing", "YinShang", "YangShang",
    "YinQu", "YangQu", "YinRu", "YangRu",
), strict=True))

# Simplified hanzi -> (part of speech, scenario, gloss). The order is the
# tie-break for stable ids; do not reorder published entries.
CANDIDATES: tuple[tuple[str, str, str, str], ...] = (
    ("老师", "noun", "sc0002", "教书的人"),
    ("朋友", "noun", "sc0002", "有交情的人"),
    ("护士", "noun", "sc0002", "照顾病人的人"),
    ("警察", "noun", "sc0002", "维持治安的人"),
    ("司机", "noun", "sc0002", "开车的人"),
    ("工人", "noun", "sc0002", "做工的人"),
    ("农民", "noun", "sc0002", "种田的人"),
    ("商人", "noun", "sc0002", "做买卖的人"),
    ("律师", "noun", "sc0002", "替人打官司的人"),
    ("记者", "noun", "sc0002", "采访写新闻的人"),
    ("歌手", "noun", "sc0002", "唱歌的人"),
    ("老板", "noun", "sc0002", "开店雇人的人"),
    ("邻居", "noun", "sc0002", "住在隔壁的人"),
    ("客人", "noun", "sc0002", "来拜访的人"),
    ("主人", "noun", "sc0002", "招待客人的人"),
    ("男人", "noun", "sc0002", "成年男性"),
    ("女人", "noun", "sc0002", "成年女性"),
    ("大人", "noun", "sc0002", "成年人"),
    ("小人", "noun", "sc0002", "小孩子"),
    ("老人", "noun", "sc0002", "年纪大的人"),
    ("孩子", "noun", "sc0002", "未成年的人"),
    ("儿子", "noun", "sc0002", "男性子女"),
    ("女儿", "noun", "sc0002", "女性子女"),
    ("哥哥", "noun", "sc0002", "年长的男性同辈"),
    ("姐姐", "noun", "sc0002", "年长的女性同辈"),
    ("妹妹", "noun", "sc0002", "年幼的女性同辈"),
    ("爸爸", "noun", "sc0002", "父亲"),
    ("妈妈", "noun", "sc0002", "母亲"),
    ("叔叔", "noun", "sc0002", "父亲的弟弟"),
    ("阿姨", "noun", "sc0002", "母亲的姐妹或泛称"),
    ("小姐", "noun", "sc0002", "对年轻女性的称呼"),
    ("太太", "noun", "sc0002", "对已婚女性的称呼"),
    ("师傅", "noun", "sc0002", "对有手艺者的称呼"),
    ("今天", "noun", "sc0006", "说话的这一天"),
    ("明天", "noun", "sc0006", "今天之后的一天"),
    ("昨天", "noun", "sc0006", "今天之前的一天"),
    ("前天", "noun", "sc0006", "昨天之前的一天"),
    ("夜里", "noun", "sc0006", "天黑以后"),
    ("半夜", "noun", "sc0006", "夜里十二点前后"),
    ("以前", "noun", "sc0006", "过去的时候"),
    ("今年", "noun", "sc0006", "现在的这一年"),
    ("明年", "noun", "sc0006", "下一年"),
    ("前年", "noun", "sc0006", "去年之前的一年"),
    ("春天", "noun", "sc0006", "一年第一季"),
    ("秋天", "noun", "sc0006", "一年第三季"),
    ("冬天", "noun", "sc0006", "一年最冷的一季"),
    ("星期", "noun", "sc0006", "七天一轮的计时"),
    ("礼拜", "noun", "sc0006", "星期"),
    ("周末", "noun", "sc0006", "一周休息的日子"),
    ("节日", "noun", "sc0006", "有庆祝的日子"),
    ("春节", "noun", "sc0006", "农历新年"),
    ("美国", "proper_noun", "sc0006", "北美洲的国家"),
    ("英国", "proper_noun", "sc0006", "欧洲的国家"),
    ("法国", "proper_noun", "sc0006", "欧洲的国家"),
    ("德国", "proper_noun", "sc0006", "欧洲的国家"),
    ("日本", "proper_noun", "sc0006", "东亚的国家"),
    ("北京", "proper_noun", "sc0006", "中国的首都"),
    ("南京", "proper_noun", "sc0006", "江苏省会"),
    ("杭州", "proper_noun", "sc0006", "浙江的省会"),
    ("苏州", "proper_noun", "sc0006", "江苏的城市"),
    ("台湾", "proper_noun", "sc0006", "中国的岛屿省份"),
    ("外国", "noun", "sc0006", "本国以外的地方"),
    ("本地", "noun", "sc0006", "说话人所在的地方"),
    ("城市", "noun", "sc0006", "人口密集的地方"),
    ("农村", "noun", "sc0006", "种田人聚居的地方"),
    ("家乡", "noun", "sc0006", "出生长大的地方"),
    ("邮局", "noun", "sc0003", "寄信寄包裹的地方"),
    ("商店", "noun", "sc0004", "卖东西的地方"),
    ("宾馆", "noun", "sc0003", "住旅客的地方"),
    ("公园", "noun", "sc0003", "供人游玩的地方"),
    ("车站", "noun", "sc0003", "上下车的地方"),
    ("机场", "noun", "sc0003", "飞机起降的地方"),
    ("码头", "noun", "sc0003", "上下船的地方"),
    ("图书馆", "noun", "sc0003", "借书看书的地方"),
    ("博物馆", "noun", "sc0003", "陈列文物的地方"),
    ("超市", "noun", "sc0004", "自选商品的商店"),
    ("市场", "noun", "sc0004", "买卖东西的场所"),
    ("厕所", "noun", "sc0003", "解手的地方"),
    ("厨房", "noun", "sc0001", "做饭的地方"),
    ("卧室", "noun", "sc0001", "睡觉的房间"),
    ("客厅", "noun", "sc0001", "接待客人的房间"),
    ("办公室", "noun", "sc0002", "办公的地方"),
    ("房子", "noun", "sc0003", "住人的建筑"),
    ("大门", "noun", "sc0003", "房子主要的门"),
    ("桌子", "noun", "sc0001", "放东西的家具"),
    ("电话", "noun", "sc0002", "通话的器具"),
    ("手机", "noun", "sc0002", "随身带的电话"),
    ("冰箱", "noun", "sc0001", "冷藏食物的柜子"),
    ("面条", "noun", "sc0001", "用面粉做的条状食物"),
    ("包子", "noun", "sc0001", "有馅的蒸制面食"),
    ("馒头", "noun", "sc0001", "无馅的蒸制面食"),
    ("面包", "noun", "sc0001", "烤制的面食"),
    ("水果", "noun", "sc0001", "植物的甜果实"),
    ("苹果", "noun", "sc0001", "常见的圆形水果"),
    ("香蕉", "noun", "sc0001", "长条形的黄色水果"),
    ("橘子", "noun", "sc0001", "有瓣的柑橘类水果"),
    ("西瓜", "noun", "sc0001", "夏天吃的大个瓜"),
    ("蔬菜", "noun", "sc0001", "做菜用的植物"),
    ("白菜", "noun", "sc0001", "常见的叶菜"),
    ("萝卜", "noun", "sc0001", "长在地里的根菜"),
    ("猪肉", "noun", "sc0001", "猪的肉"),
    ("牛肉", "noun", "sc0001", "牛的肉"),
    ("鸡肉", "noun", "sc0001", "鸡的肉"),
    ("鱼肉", "noun", "sc0001", "鱼的肉"),
    ("大蒜", "noun", "sc0001", "有辛辣味的调料"),
    ("红色", "adj", "sc0004", "像血的颜色"),
    ("黄色", "adj", "sc0004", "像金子的颜色"),
    ("蓝色", "adj", "sc0004", "像晴空的颜色"),
    ("白色", "adj", "sc0004", "像雪的颜色"),
    ("黑色", "adj", "sc0004", "像墨的颜色"),
    ("绿色", "adj", "sc0004", "像草的颜色"),
    ("颜色", "noun", "sc0004", "物体的色彩"),
    ("大小", "noun", "sc0004", "尺寸"),
    ("高低", "noun", "sc0004", "高度"),
    ("快慢", "noun", "sc0004", "速度"),
    ("早晚", "noun", "sc0006", "时间的先后"),
    ("新旧", "noun", "sc0004", "东西的新陈"),
    ("胖瘦", "noun", "sc0004", "体形的肥瘦"),
    ("宽窄", "noun", "sc0004", "宽度的多少"),
    ("谢谢", "interjection", "sc0005", "表示感谢"),
    ("没关系", "phrase", "sc0005", "表示不介意"),
    ("恭喜", "verb", "sc0005", "祝贺别人"),
    ("麻烦", "verb", "sc0005", "请人帮忙时的客套"),
    ("帮忙", "verb", "sc0005", "替人出力"),
    ("原谅", "verb", "sc0005", "不再责怪"),
    ("客气", "adj", "sc0005", "待人礼貌谦让"),
    ("礼貌", "adj", "sc0005", "言行得体"),
    ("开心", "adj", "sc0005", "心里高兴"),
    ("幸福", "adj", "sc0005", "生活美满"),
    ("满意", "adj", "sc0005", "合乎心意"),
    ("喜欢", "verb", "sc0005", "对人有好感"),
    ("一个", "phrase", "sc0004", "数量一"),
    ("第一", "numeral", "sc0004", "次序最前"),
    ("第二", "numeral", "sc0004", "次序第二"),
    ("一半", "numeral", "sc0004", "二分之一"),
    ("一起", "adv", "sc0005", "一同"),
    ("一直", "adv", "sc0006", "持续不停"),
    ("立刻", "adv", "sc0006", "马上"),
    ("刚刚", "adv", "sc0006", "不久前"),
    ("常常", "adv", "sc0006", "经常"),
    ("总是", "adv", "sc0006", "一向如此"),
    ("有时候", "adv", "sc0006", "某些时候"),
    ("前边", "noun", "sc0003", "前面的方位"),
    ("里面", "noun", "sc0003", "内部的方位"),
    ("外面", "noun", "sc0003", "外部的方位"),
    ("旁边", "noun", "sc0003", "侧边的方位"),
    ("对面", "noun", "sc0003", "正前方的另一边"),
    ("公鸡", "noun", "sc0001", "雄性的鸡"),
    ("母鸡", "noun", "sc0001", "雌性的鸡"),
    ("小狗", "noun", "sc0001", "幼小的狗"),
    ("小猫", "noun", "sc0001", "幼小的猫"),
    ("老鼠", "noun", "sc0001", "常见的啮齿动物"),
    ("老虎", "noun", "sc0001", "大型猫科猛兽"),
    ("大象", "noun", "sc0001", "鼻子很长的巨兽"),
    ("猴子", "noun", "sc0001", "善攀爬的灵长动物"),
    ("兔子", "noun", "sc0001", "长耳短尾的动物"),
    ("马", "noun", "sc0001", "供骑乘的家畜"),
    ("牛", "noun", "sc0001", "耕田产奶的家畜"),
    ("羊", "noun", "sc0001", "产毛产奶的家畜"),
    ("猪", "noun", "sc0001", "常见的肉用家畜"),
    ("狗", "noun", "sc0001", "看家护院的动物"),
    ("猫", "noun", "sc0001", "捉老鼠的家畜"),
    ("鸟", "noun", "sc0001", "有翅膀的动物"),
    ("外公", "noun", "sc0002", "母亲的父亲"),
    ("外婆", "noun", "sc0002", "母亲的母亲"),
    ("舅舅", "noun", "sc0002", "母亲的兄弟"),
    ("舅妈", "noun", "sc0002", "舅舅的妻子"),
    ("姑姑", "noun", "sc0002", "父亲的姐妹"),
    ("姨妈", "noun", "sc0002", "母亲的姐妹"),
    ("表哥", "noun", "sc0002", "年长的男性表亲"),
    ("表姐", "noun", "sc0002", "年长的女性表亲"),
    ("堂哥", "noun", "sc0002", "年长的男性堂亲"),
    ("堂姐", "noun", "sc0002", "年长的女性堂亲"),
    ("侄子", "noun", "sc0002", "兄弟的儿子"),
    ("外甥", "noun", "sc0002", "姐妹的儿子"),
    ("姐妹", "noun", "sc0002", "姐姐和妹妹"),
    ("同学", "noun", "sc0002", "一起读书的人"),
    ("病人", "noun", "sc0002", "生病的人"),
    ("药", "noun", "sc0002", "治病的东西"),
    ("头痛", "noun", "sc0002", "头部疼痛"),
    ("身体", "noun", "sc0002", "人的躯体"),
    ("健康", "adj", "sc0002", "身体好"),
    ("夜宵", "noun", "sc0001", "夜里吃的饭"),
    ("点心", "noun", "sc0001", "正餐以外的吃食"),
    ("冰淇淋", "noun", "sc0001", "冷冻的甜食"),
    ("果汁", "noun", "sc0001", "水果榨的饮料"),
    ("矿泉水", "noun", "sc0001", "瓶装的饮用水"),
    ("白酒", "noun", "sc0001", "蒸馏的烈酒"),
    ("红酒", "noun", "sc0001", "葡萄酿的酒"),
    ("开水", "noun", "sc0001", "烧开的水"),
    ("鞋子", "noun", "sc0004", "脚上穿的"),
    ("袜子", "noun", "sc0004", "脚上套的"),
    ("帽子", "noun", "sc0004", "头上戴的"),
    ("手套", "noun", "sc0004", "手上戴的"),
    ("眼镜", "noun", "sc0004", "戴在眼前的"),
    ("手表", "noun", "sc0004", "戴在腕上的计时器"),
    ("戒指", "noun", "sc0004", "戴在指上的饰物"),
    ("项链", "noun", "sc0004", "戴在颈上的饰物"),
    ("包", "noun", "sc0004", "装东西的袋"),
    ("伞", "noun", "sc0004", "挡雨的东西"),
    ("钥匙", "noun", "sc0004", "开锁的东西"),
    ("天气", "noun", "sc0003", "阴晴冷暖的状况"),
    ("太阳", "noun", "sc0003", "白天的恒星"),
    ("月亮", "noun", "sc0006", "夜里的卫星"),
    ("星星", "noun", "sc0006", "夜空的光点"),
    ("雷", "noun", "sc0003", "下雨时的巨响"),
    ("晴天", "noun", "sc0003", "没有云雨的天气"),
    ("阴天", "noun", "sc0003", "云多的天气"),
    ("热天", "noun", "sc0003", "炎热的季节"),
    ("实验室", "noun", "sc0003", "做实验的地方"),
    ("电梯", "noun", "sc0003", "升降的机器"),
    ("楼梯", "noun", "sc0003", "上下楼的台阶"),
    ("门口", "noun", "sc0003", "门的前面"),
    ("墙壁", "noun", "sc0003", "房间的立面"),
    ("地板", "noun", "sc0003", "房间的地面"),
    ("天花板", "noun", "sc0003", "房间的顶面"),
    ("火车", "noun", "sc0003", "铁路上跑的列车"),
    ("公交车", "noun", "sc0003", "城里按线跑的客车"),
    ("地铁", "noun", "sc0003", "地下跑的列车"),
    ("飞机", "noun", "sc0003", "天上飞的交通工具"),
    ("轮船", "noun", "sc0003", "水上跑的大船"),
    ("船", "noun", "sc0003", "水上的交通工具"),
    ("站台", "noun", "sc0003", "上下车的地方"),
    ("座位", "noun", "sc0003", "坐的位置"),
    ("护照", "noun", "sc0003", "出国用的证件"),
    ("身份证", "noun", "sc0003", "证明身份的证件"),
    ("清明", "noun", "sc0006", "扫墓的节气"),
    ("国庆", "noun", "sc0006", "建国的纪念日"),
    ("元旦", "noun", "sc0006", "一月一日"),
    ("圣诞", "noun", "sc0006", "十二月二十五日"),
    ("结婚", "verb", "sc0002", "成为夫妻"),
    ("婚礼", "noun", "sc0002", "结婚的仪式"),
    ("礼物", "noun", "sc0005", "送人的东西"),
    ("红包", "noun", "sc0006", "装钱的红色封套"),
    ("烟花", "noun", "sc0006", "节庆放的火焰"),
    ("拜年", "verb", "sc0006", "春节向人祝贺"),
    ("团圆", "verb", "sc0006", "一家人聚在一起"),
    ("一", "numeral", "sc0004", "最小的正整数"),
    ("二", "numeral", "sc0004", "一加一"),
    ("四", "numeral", "sc0004", "三加一"),
    ("六", "numeral", "sc0004", "五加一"),
    ("七", "numeral", "sc0004", "六加一"),
    ("八", "numeral", "sc0004", "七加一"),
    ("九", "numeral", "sc0004", "八加一"),
    ("十", "numeral", "sc0004", "九加一"),
    ("十一", "numeral", "sc0004", "十加一"),
    ("十二", "numeral", "sc0004", "十加二"),
    ("十四", "numeral", "sc0004", "十加四"),
    ("十六", "numeral", "sc0004", "十加六"),
    ("十七", "numeral", "sc0004", "十加七"),
    ("十八", "numeral", "sc0004", "十加八"),
    ("十九", "numeral", "sc0004", "十加九"),
    ("二十", "numeral", "sc0004", "两个十"),
    ("四十", "numeral", "sc0004", "四个十"),
    ("六十", "numeral", "sc0004", "六个十"),
    ("七十", "numeral", "sc0004", "七个十"),
    ("八十", "numeral", "sc0004", "八个十"),
    ("九十", "numeral", "sc0004", "九个十"),
    ("一百", "numeral", "sc0004", "十个十"),
    ("一千", "numeral", "sc0004", "十个百"),
    ("一万", "numeral", "sc0004", "十个千"),
    ("大米", "noun", "sc0001", "未煮的稻米"),
    ("小米", "noun", "sc0001", "小粒的谷物"),
    ("玉米", "noun", "sc0001", "长在棒上的谷物"),
    ("小麦", "noun", "sc0001", "做面粉的谷物"),
    ("面粉", "noun", "sc0001", "磨碎的麦子"),
    ("米粉", "noun", "sc0001", "米做的粉条"),
    ("粽子", "noun", "sc0001", "竹叶包的糯米食品"),
    ("馄饨", "noun", "sc0001", "薄皮包馅的汤食"),
    ("豆浆", "noun", "sc0001", "黄豆磨的饮料"),
    ("青菜", "noun", "sc0001", "绿色的叶菜"),
    ("黄瓜", "noun", "sc0001", "长条形的瓜"),
    ("冬瓜", "noun", "sc0001", "大而清淡的瓜"),
    ("南瓜", "noun", "sc0001", "橙黄色的瓜"),
    ("豆腐", "noun", "sc0001", "黄豆做的食品"),
    ("羊肉", "noun", "sc0001", "羊的肉"),
    ("鸭肉", "noun", "sc0001", "鸭的肉"),
    ("鹅肉", "noun", "sc0001", "鹅的肉"),
    ("虾", "noun", "sc0001", "水中的小甲壳动物"),
    ("蟹", "noun", "sc0001", "有钳的甲壳动物"),
    ("香肠", "noun", "sc0001", "灌好的肉肠"),
    ("火腿", "noun", "sc0001", "腌制的腿肉"),
    ("腊肉", "noun", "sc0001", "腌腊的猪肉"),
    ("醋", "noun", "sc0001", "酸味的调料"),
    ("糖", "noun", "sc0001", "甜味的调料"),
    ("酱", "noun", "sc0001", "浓稠的调味品"),
    ("茶杯", "noun", "sc0001", "喝茶的杯子"),
    ("茶壶", "noun", "sc0001", "泡茶的壶"),
    ("盘子", "noun", "sc0001", "盛菜的浅器皿"),
    ("刀子", "noun", "sc0001", "切东西的工具"),
    ("叉子", "noun", "sc0001", "叉食物的餐具"),
    ("杯子", "noun", "sc0001", "喝水的器皿"),
    ("瓶子", "noun", "sc0001", "装液体的容器"),
    ("锅", "noun", "sc0001", "烧菜的器具"),
    ("炉子", "noun", "sc0001", "生火做饭的器具"),
    ("微波炉", "noun", "sc0001", "用微波加热的电器"),
    ("刷牙", "verb", "sc0002", "清洁牙齿"),
    ("梳头", "verb", "sc0002", "整理头发"),
    ("化妆", "verb", "sc0002", "修饰面容"),
    ("打呼", "verb", "sc0001", "睡觉时发出鼾声"),
    ("加班", "verb", "sc0002", "延后下班"),
    ("早退", "verb", "sc0002", "提前下班"),
    ("回答", "verb", "sc0005", "应答别人的话"),
    ("提问", "verb", "sc0002", "向人发问"),
    ("通知", "verb", "sc0005", "把事告诉人"),
    ("拒绝", "verb", "sc0005", "不答应"),
    ("同意", "verb", "sc0005", "答应"),
    ("建议", "verb", "sc0005", "提出主张"),
    ("感谢", "verb", "sc0005", "表示谢意"),
    ("安慰", "verb", "sc0005", "宽解别人"),
    ("鼓励", "verb", "sc0005", "给人打气"),
    ("爱", "verb", "sc0005", "深深喜欢"),
    ("恨", "verb", "sc0005", "深深厌恶"),
    ("害羞", "adj", "sc0005", "怕生难为情"),
    ("乱", "adj", "sc0005", "没有秩序"),
    ("聪明", "adj", "sc0005", "脑子灵"),
    ("善良", "adj", "sc0005", "心地好"),
    ("老实", "adj", "sc0005", "诚实本分"),
    ("小气", "adj", "sc0005", "舍不得花钱"),
    ("勇敢", "adj", "sc0005", "不怕危险"),
    ("安静", "adj", "sc0005", "没有声响"),
    ("帮助", "verb", "sc0005", "给人方便"),
    ("照顾", "verb", "sc0005", "照看料理"),
    ("保护", "verb", "sc0005", "使不受损害"),
    ("支持", "verb", "sc0005", "赞成并帮助"),
    ("领导", "verb", "sc0002", "带领大家"),
    ("管理", "verb", "sc0002", "负责打理"),
    ("负责", "verb", "sc0002", "担起责任"),
    ("完成", "verb", "sc0002", "做完"),
    ("开始", "verb", "sc0006", "起头"),
    ("结束", "verb", "sc0006", "收尾"),
    ("继续", "verb", "sc0006", "接着做"),
    ("停止", "verb", "sc0006", "不再进行"),
    ("改变", "verb", "sc0005", "变得不同"),
    ("所以", "adv", "sc0005", "表示结果"),
    ("可是", "adv", "sc0005", "表示转折"),
    ("或者", "adv", "sc0005", "表示选择"),
    ("虽然", "adv", "sc0005", "表示让步"),
    ("也许", "adv", "sc0005", "表示不确定"),
    ("大概", "adv", "sc0005", "表示约略"),
    ("必须", "adv", "sc0005", "表示一定要"),
    ("这里", "pronoun", "sc0003", "近指的处所"),
    ("这个", "pronoun", "sc0004", "近指的事物"),
    ("什么", "pronoun", "sc0002", "疑问代词"),
    ("谁", "pronoun", "sc0002", "问人的代词"),
    ("什么时候", "phrase", "sc0006", "问时间的说法"),
)

SCENARIOS: tuple[str, ...] = ("sc0001", "sc0002", "sc0003", "sc0004", "sc0005", "sc0006")
POS_VALUES: frozenset[str] = frozenset(
    {
        "noun",
        "verb",
        "adj",
        "adv",
        "pronoun",
        "numeral",
        "measure",
        "particle",
        "interjection",
        "proper_noun",
        "phrase",
    }
)
_QY_TONE5 = {"1": "陰平", "5": "陰去", "6": "陽去", "7": "陰入", "8": "陽入"}
_QY_ROW = re.compile(r"^([a-z]+)([1-8])$")
_ROW_FIELDS = 2


@dataclass(frozen=True)
class Reading:
    """One resolved character reading inside a teaching word."""

    hanzi_trad: str
    spelling: str
    tone8: str


@dataclass(frozen=True)
class TeachingWord:
    """A teaching word with resolved per-character readings."""

    hanzi: str
    hanzi_trad: str
    pos: str
    scenario: str
    gloss: str
    readings: tuple[Reading, ...]

    @property
    def monosyllabic(self) -> bool:
        return len(self.hanzi) == 1


class VocabularyError(RuntimeError):
    """Raised when the curated table or its input data is malformed."""


def load_qieyun5(path: Path) -> dict[str, frozenset[str]]:
    """Map a traditional hanzi to its derived five-tone classes.

    ``qieyun_zaonhe`` rows are ``hanzi<TAB>spelling<digit><TAB>weight``;
    only rows whose spelling ends in a tone digit are considered.
    """
    table: dict[str, set[str]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split("\t")
        if line.startswith("#") or len(parts) < _ROW_FIELDS:
            continue
        match = _QY_ROW.match(parts[1].strip())
        if match is None:
            continue
        table.setdefault(parts[0], set()).add(_QY_TONE5[match.group(2)])
    return {hanzi: frozenset(tones) for hanzi, tones in table.items()}


def _resolver(
    single_spellings: Mapping[str, Sequence[str]],
    tone8: Callable[[str], frozenset[str]],
    qieyun5: Mapping[str, frozenset[str]],
) -> Callable[[str], str | None]:
    """Return a character resolver: trad hanzi -> unique tone8 or None."""

    def resolve(hanzi: str) -> str | None:
        spellings = single_spellings.get(hanzi, ())
        if not spellings:
            return None
        classes = tone8(hanzi)
        if not classes:
            return None
        derived = qieyun5.get(hanzi, frozenset())
        narrowed = {tone for tone in classes if TO_TONE5[tone] in derived}
        if len(narrowed) == 1:
            return NAME_TO_TONE8[next(iter(narrowed))]
        return None

    return resolve


def _convert(hanzi: str) -> str:
    if OpenCC is None:  # pragma: no cover
        raise VocabularyError("opencc is required to convert simplified hanzi")
    converter = OpenCC("s2t")
    converted: str = converter.convert(hanzi)
    return converted


def _validate_row(pos: str, scenario: str, gloss: str) -> str | None:
    """Return a drop reason, or None when the row is well formed."""
    if pos not in POS_VALUES:
        return f"bad pos {pos}"
    if scenario not in SCENARIOS:
        return f"bad scenario {scenario}"
    if not gloss or any(mark in gloss for mark in ("；", "同义", "词源")):
        return "gloss is not a single plain sentence"
    return None


def _resolve_word(
    row: tuple[str, str, str, str],
    *,
    compounds: Mapping[str, Sequence[str]],
    single_spellings: Mapping[str, Sequence[str]],
    resolve: Callable[[str], str | None],
) -> tuple[TeachingWord | None, str | None]:
    """Resolve one curated row; returns (word, drop reason)."""
    hanzi, pos, scenario, gloss = row
    trad = _convert(hanzi)
    if len(trad) != len(hanzi):
        return None, "simplified/traditional length mismatch"
    if len(hanzi) == 1:
        tone = resolve(trad)
        spellings = single_spellings.get(trad, ())
        if tone is None or len(set(spellings)) != 1:
            return None, "character reading is ambiguous"
        reading = Reading(trad, spellings[0], tone)
        return TeachingWord(hanzi, trad, pos, scenario, gloss, (reading,)), None
    # A dedicated compound row fixes the reading; otherwise the word is
    # read as the concatenation of its characters' single readings.
    candidates = list(compounds.get(trad, ()))
    joined = _joined_spelling(trad, single_spellings, resolve)
    if joined is not None:
        candidates.append(joined)
    for spelling in candidates:
        tokens = spelling.split()
        if len(tokens) != len(trad):
            continue
        readings = _read_tokens(trad, tokens, resolve)
        if readings is not None:
            word = TeachingWord(hanzi, trad, pos, scenario, gloss, readings)
            return word, None
    return None, "no reading with unambiguous per-character tone"


def _read_tokens(
    trad: str, tokens: Sequence[str], resolve: Callable[[str], str | None]
) -> tuple[Reading, ...] | None:
    readings: list[Reading] = []
    for char, token in zip(trad, tokens, strict=True):
        tone = resolve(char)
        if tone is None:
            return None
        readings.append(Reading(char, token, tone))
    return tuple(readings)


def _joined_spelling(
    trad: str,
    single_spellings: Mapping[str, Sequence[str]],
    resolve: Callable[[str], str | None],
) -> str | None:
    """Join the characters' unique single readings into one spelling."""
    tokens: list[str] = []
    for char in trad:
        spellings = {spelling for spelling in single_spellings.get(char, ())}
        if len(spellings) != 1 or resolve(char) is None:
            return None
        tokens.append(next(iter(spellings)))
    return " ".join(tokens)


def resolve_words(
    *,
    compounds: Mapping[str, Sequence[str]],
    single_spellings: Mapping[str, Sequence[str]],
    tone8: Callable[[str], frozenset[str]],
    qieyun5: Mapping[str, frozenset[str]],
) -> tuple[list[TeachingWord], list[tuple[str, str]]]:
    """Resolve the curated table; returns (words, dropped)."""
    resolve = _resolver(single_spellings, tone8, qieyun5)
    words: list[TeachingWord] = []
    dropped: list[tuple[str, str]] = []
    seen: set[str] = set()
    for hanzi, pos, scenario, gloss in CANDIDATES:
        if hanzi in seen:
            dropped.append((hanzi, "duplicate entry"))
            continue
        seen.add(hanzi)
        reason = _validate_row(pos, scenario, gloss)
        if reason is not None:
            dropped.append((hanzi, reason))
            continue
        word, reason = _resolve_word(
            (hanzi, pos, scenario, gloss),
            compounds=compounds,
            single_spellings=single_spellings,
            resolve=resolve,
        )
        if word is None:
            dropped.append((hanzi, reason or "unresolved"))
        else:
            words.append(word)
    return words, dropped


def reading_keys(words: Iterable[TeachingWord]) -> list[tuple[str, str, str]]:
    """Distinct ``(hanzi_trad, spelling, tone8)`` reading keys, in order."""
    seen: dict[tuple[str, str, str], None] = {}
    for word in words:
        for reading in word.readings:
            seen.setdefault((reading.hanzi_trad, reading.spelling, reading.tone8), None)
    return list(seen)
