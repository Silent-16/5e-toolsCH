#!/usr/bin/env python3
"""轉換後驗證閘門：殘留簡體字掃描（零殘留）＋歧義字檢查。

使用者裁決（2026-12-27）：不接受 OpenCC 偶爾漏轉。轉換後逐字掃描
「單字再跑一次 s2twp 還會變」的字元；白名單字元只允許出現在核准語境，
其餘一律列為不合格，補術語表/規則後重跑，直到歸零。

白名單理由（法術試作 v1 掃描結果逐字判讀）：
- 书：只允許在譯者署名「不全书」內（使用者裁決 3A 保留原名）。
- 岩：岩石/岩漿等台灣標準寫法（巖為異體）。
- 游：游泳的游（遊為遊玩/旅遊）。
- 干：干擾/若干/干涉的干（幹為做事/幹部）。
- 里：英里/半里/一里等距離單位（裡為裡面）。
- 斗：斗篷/漏斗的斗（鬥為戰鬥）。
- 托：專名普雷斯托（託為委託）。
- 占：占卜的占（佔為佔據）。
- 凶：凶兆的凶（兇為兇手/兇猛，台灣凶/兇並用，凶兆為慣用寫法）。

歧義字檢查（一對多，殘留掃描抓不到的選字錯誤）：
- 已知誤轉模式出現即不合格：幹燥、位麵、隻影響、光球后等「后」漏轉。
- 后 只允許皇后/王后/太后等專名，其餘出現即列可疑。
- 統計后/後、干/幹/乾、里/裡、面/麵、髮/發、只/隻 出現次數供人工抽查。
"""
import collections
import json
import re
import urllib.parse
from pathlib import Path

from opencc import OpenCC

HANZI = re.compile(r"[一-鿿]")

# 白名單：字元 -> 核准語境 regex（出現處必須符合，否則不合格）
WHITELIST = {
    "书": r"不全书",
    # 岩為台灣標準字形（巖為異體），pingstudio 譯名含岩魔/岩釘/岩骨等
    # 岩+X 複合詞皆正確，不列殘留
    "岩": r"岩",
    "游": r"(游魚|浮游|洄游|潛游|游來游去|游泳|上游|下游|中游)",
    "干": r"(干將|干邑|干係|不相干|無干|干鏚|干(擾|涉|預)|若干)",
    # 里：距離單位、百里香、鄰里村里，及音譯專名（克里斯/德里克等）
    "里": r"(哈爾里|葛里|里茲|里科|百里|富里|謝里|烏里|提里|里布|佛羅里達|阿沙里|里納爾多|美里|赫里|古里|誇里|五里|十五里|三里|傻里傻氣|里維拉|納里|幾里|萬里|歇斯底里|米里|波里|霍里|芬里|千里|十里|數里|蘇里|凱里|歐里|斯里|梅里|貝里|瑟里|多里|佐克里|克里|傑里|托里|密里|拉克里|里什|里格|里歐|里耳|英里|半里|一里|公里|海里|\d+\s*里|里程|百里香|鄰里|村里|鄉里|里拉|里斯|德里|布里|特里|格里|阿里|卡里|普里|伊里|基里|切里|哈里|馬里|查里|亨里|弗里|奧里|埃里|安里|巴里|達里|加里|拉里|薩里|塔里|瓦里|扎里|奇里|希里|西里|比里|迪里|菲里|戈里|胡里|吉里|科里|盧里|莫里|諾里|帕里|齊里|桑里|圖里|維里|亞里|尤里|澤里|里爾|里奧|里奇|里德|里昂|里約|里根|里姆|里夫|里希|里亞|里安|里克|里娜|里博|里甘|里姆|里賈)",
    "斗": r"(斗牛|一斗|跟斗|冰斗|斗折|斗酒|一斗煙|五斗櫃|筋斗|星斗|料斗|斗篷|漏斗|煙斗|菸斗|斗笠|斗膽|斗轉|斗室)",
    # 托：托盤/托架等器物詞，及音譯專名（斯托弗/墨菲斯托等）
    "托": r"(烘托|布托|相托|摩托|托蒂|托起|奧利托|托希|索托|布魯托|襯托|和盤托出|茶托|托住|赫托|普托|托(盤|架|付|運|夢|孤|兒|管|缽)|烏托邦|斯托|克托|曼托|蘭托|奧托|托爾|托馬|托克|托拉|托里|托洛|托瓦|托弗|托費|托恩|托特|托夫|托米|托羅|托利|托維|托尼|托比|托德|托賓|托斯|托門|托格|托布|托奇|托亞|托安)",
    "占": r"占(卜|星)",
    "凶": r"(吉凶|凶(兆|險|吉|手|猛|惡|狠|暴|悍))",
    # 以下為繁體正確同形字（OpenCC 單字會轉，但語境中本字正確）
    "征": r"(征程|東征|南征|長征|征(服|伐|戰|途|討|召|稅)|出征|遠征)",
    "伙": r"(伙伴|團伙|傢伙|伙食)",
    "准": r"(准入|恩准|獲准|准(許|將)|批准)",
    "栗": r"(醋栗|花栗鼠|栗(色|子)|戰栗)",
    "丑": r"(小丑|丑(角|時))",
    "划": r"(划向|划動|划行|划槳|划著|划來|划(艇|船|水|算|破))",
    "夸": r"(夸爾|夸(脫|特|克))",
    "台": r"(指揮台|天台|台(詞|南|北|中|東|灣))",
    "郁": r"(馥郁|濃郁|郁金香)",
    "采": r"(尼采|興高采烈|風采|無精打采)",
    "吁": r"吁吁",
    "佣": r"佣金",
    "腌": r"腌臢",
    "云": r"不知所云",
    "几": r"茶几",
    "杰": r"(阿杰|杰特)",
    "幺": r"幺點",
}

# 已知誤轉模式：出現即不合格
BAD_PATTERNS = {
    "幹燥": "應為乾燥",
    "位麵": "應為位面",
    "隻影響": "應為只影響",
    "不死生物生物": "亡靈生物複合詞誤傷",
    "召喚喚": "咒喚術語誤傷",
}

AMBIGUOUS = "后後干幹乾里裡面麵髮發只隻"


def walk_strings(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            # translator 是譯者署名，原樣保留（不全书、东风等簡體名
            # 皆為署名，2026-12-27 使用者裁決），不列入殘留掃描；
            # 狀態標籤机翻/AI翻译由 build_site 合併時轉繁。
            if k == "translator":
                continue
            yield from walk_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk_strings(v)
    elif isinstance(obj, str):
        yield obj


def validate_dir(out_dir: Path):
    cc = OpenCC("s2twp")
    files = sorted(out_dir.rglob("*.json"))
    residual = collections.Counter()       # 不合格殘留
    residual_ctx = {}
    whitelisted = collections.Counter()    # 白名單核准出現
    bad = collections.Counter()
    ambig = collections.Counter()
    hanzi = 0
    tags = 0
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))  # parse 失敗即拋錯
        for s in walk_strings(data):
            # percent-encoded 名稱 hash（搜尋索引 u/uh）解碼後一併掃，
            # 否則編碼內的簡體殘留閘門看不見（2026-12-27 DM 帷幕 bug）
            if "%" in s:
                s = urllib.parse.unquote(s)
            tags += s.count("{@")
            for pat in BAD_PATTERNS:
                if pat in s:
                    bad[pat] += s.count(pat)
            for ch in AMBIGUOUS:
                ambig[ch] += s.count(ch)
            # 后 專名以外出現列可疑
            for m in re.finditer("后", s):
                if not re.search(r"(皇|王|太|天|蜂|蟻)后", s[max(0, m.start() - 1):m.start() + 1]):
                    residual["后(非專名)"] += 1
                    residual_ctx.setdefault(
                        "后(非專名)", s[max(0, m.start() - 12):m.start() + 13])
            for m in HANZI.finditer(s):
                ch = m.group(0)
                hanzi += 1
                if cc.convert(ch) == ch:
                    continue
                if ch == "后":
                    continue  # 上面已用專名規則判讀
                if ch in WHITELIST:
                    window = s[max(0, m.start() - 4):m.start() + 5]
                    if re.search(WHITELIST[ch], window):
                        whitelisted[ch] += 1
                    else:
                        residual[ch] += 1
                        residual_ctx.setdefault(ch, window)
                else:
                    residual[ch] += 1
                    residual_ctx.setdefault(
                        ch, s[max(0, m.start() - 12):m.start() + 13])
    return {
        "files": len(files),
        "hanzi": hanzi,
        "tags": tags,
        "residual": dict(residual),
        "residual_ctx": residual_ctx,
        "whitelisted": dict(whitelisted),
        "bad_patterns": dict(bad),
        "ambiguous_counts": {ch: ambig[ch] for ch in AMBIGUOUS},
        "passed": not residual and not bad,
    }


if __name__ == "__main__":
    import sys
    result = validate_dir(Path(sys.argv[1]))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result["passed"] else 1)
