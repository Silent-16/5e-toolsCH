#!/usr/bin/env python3
"""產生各分類 pingstudio 譯名覆寫表（本機工具，不在 Actions 執行）。

對照方法（沿用 analyze_categories.py）：以 ENG_name 對照
「轉換後本站譯名」vs「pingstudio 快取譯名」。
- ping 同一 ENG_name 有多種譯名時取多數決（平手取先出現者），並計 ambiguous。
- ping 譯名異體字正規化為台灣標準字形。
- ping 譯名清理：舊名無括號註記而 ping 名有尾隨括號註記時去除註記
  （ping 舊資料把充能/消耗註記烘進怪物特性名，如「傳送 (1/日)」；
  本站由資料欄位另行渲染，保留會與不同怪物的實際註記衝突）；
  ping 名內嵌英文原名（如「爪擊Claws（僅限史拉蟾）」）去除英文段。
- ping 名等於英文名（未譯）不覆寫，保留 kiwee 譯名，計 ping_untranslated。
- 查不到（ping 快取無此 ENG_name，含快取檔本身缺 ENG_name 的分類）
  保留 kiwee 譯名簡轉繁（使用者裁決 2026-12-27）。

用法：
  python3 tools/make_overrides.py --site-data ../site/data \
      --ping ~/workspace/pdf-translate --out overrides
注意：--site-data 必須是「尚未套用本分類覆寫」的轉換後資料，
old_variants 才會是 kiwee 轉繁名。
"""
import argparse
import collections
import json
import re
from pathlib import Path

# 異體字 -> 台灣標準字形（pingstudio 資料含爲/啓/着/衆/痹等異體，
# 不正規化會被零殘留閘門判為殘留）
VARIANT_MAP = str.maketrans({
    "爲": "為", "啓": "啟", "祕": "秘", "羣": "群", "僞": "偽", "涌": "湧",
    "着": "著", "衆": "眾", "痹": "痺", "裏": "裡", "嫺": "嫻", "鉢": "缽",
    "棱": "稜", "繮": "韁", "麪": "麵", "檐": "簷", "巖": "岩",
})

# slug -> (標籤, site glob, ping glob, {@tag} 名稱)
CATEGORIES = {
    "bestiary": ("怪物", "bestiary/*.json", "bestiary/*.json", ["creature"]),
    "items": ("物品", "items.json", "items.json", ["item"]),
    "items-base": ("物品（基礎）", "items-base.json", "items-base.json",
                   ["item"]),
    "class": ("職業", "class/*.json", "class/*.json",
              ["class", "classFeature", "subclassFeature"]),
    "races": ("種族", "races.json", "races.json", ["race"]),
    "feats": ("專長", "feats.json", "feats.json", ["feat"]),
    "backgrounds": ("背景", "backgrounds.json", "backgrounds.json",
                    ["background"]),
    "optionalfeatures": ("選用特性", "optionalfeatures.json",
                         "optionalfeatures.json", ["optfeature"]),
    "conditionsdiseases": ("狀態與疾病", "conditionsdiseases.json",
                           "conditionsdiseases.json",
                           ["condition", "disease", "status"]),
    "deities": ("神祇", "deities.json", "deities.json", ["deity"]),
    "objects": ("物件", "objects.json", "objects.json", ["object"]),
    "vehicles": ("載具", "vehicles.json", "vehicles.json", ["vehicle"]),
    "trapshazards": ("陷阱與危害", "trapshazards.json", "trapshazards.json",
                     ["trap", "hazard"]),
    "rewards": ("獎勵", "rewards.json", "rewards.json", ["reward"]),
    "actions": ("動作", "actions.json", "actions.json", ["action"]),
    "languages": ("語言", "languages.json", "languages.json", ["language"]),
    "charcreationoptions": ("角色創建選項", "charcreationoptions.json",
                            "charcreationoptions.json", ["charoption"]),
    "cultsboons": ("教派", "cultsboons.json", "cultsboons.json",
                   ["cult", "boon"]),
    "psionics": ("靈能", "psionics.json", "psionics.json", ["psionic"]),
    "variantrules": ("變體規則", "variantrules.json", "variantrules.json",
                     ["variantrule"]),
}

TRAILING_PAREN = re.compile(r"\s*[（(][^（）()]*[）)]\s*$")


def collect(root: Path, pattern: str):
    """ENG_name -> [譯名出現清單]（檔案排序、文件順序）。"""
    entries = collections.defaultdict(list)

    def walk(obj):
        if isinstance(obj, dict):
            eng, name = obj.get("ENG_name"), obj.get("name")
            if isinstance(eng, str) and isinstance(name, str) and eng:
                entries[eng].append(name)
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)

    for f in sorted(root.glob(pattern)):
        walk(json.loads(f.read_text(encoding="utf-8")))
    return entries


def clean_ping_name(eng, ping, old_names):
    """回傳 (清理後 ping 名, 是否清理)。"""
    name = ping.translate(VARIANT_MAP)
    cleaned = False
    stripped = re.sub(r"[\u200b-\u200f\ufeff]", "", name).strip()
    if stripped != name:
        name = stripped
        cleaned = True
    # 內嵌英文原名去除：如 爪擊Claws（僅限史拉蟾） -> 爪擊（僅限史拉蟾）
    base = re.split(r"\s*[（(]", eng)[0].strip()
    if base and base in name and name != base:
        name = name.replace(base, "")
        cleaned = True
    # 尾隨括號註記：舊名皆無括號時去除（充能/消耗/音譯註記）
    if not any("(" in o or "（" in o for o in old_names):
        stripped = TRAILING_PAREN.sub("", name).strip()
        if stripped and stripped != name:
            name = stripped
            cleaned = True
    return name, cleaned


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site-data", required=True)
    ap.add_argument("--ping", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    site_data = Path(args.site_data).expanduser()
    ping_root = Path(args.ping).expanduser()
    out = Path(args.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)

    summary = {}
    for slug, (label, sp, pp, tags) in CATEGORIES.items():
        ours = collect(site_data, sp)
        ping = collect(ping_root, pp)
        stats = collections.Counter()
        overrides = []
        for eng in sorted(ours):
            old_names = sorted(set(ours[eng]))
            stats["ours"] += 1
            if eng not in ping:
                stats["notfound"] += 1
                continue
            counts = collections.Counter(
                n.translate(VARIANT_MAP) for n in ping[eng])
            if len(counts) > 1:
                stats["ambiguous_ping"] += 1
            # 多數決；平手取先出現者
            first_seen = {}
            for i, n in enumerate(ping[eng]):
                first_seen.setdefault(n.translate(VARIANT_MAP), i)
            raw_ping = max(counts, key=lambda n: (counts[n], -first_seen[n]))
            if raw_ping == eng:
                stats["ping_untranslated"] += 1
                continue
            ping_name, cleaned = clean_ping_name(eng, raw_ping, old_names)
            # ping 快取截斷壞資料防護：單字譯名且為舊名子字串
            # （如 Duergar 灰矮人 -> 「灰」）視為壞資料，不覆寫
            if len(ping_name) == 1 and any(
                    len(o) >= 3 and ping_name in o for o in old_names):
                stats["ping_suspect"] += 1
                continue
            if cleaned:
                stats["cleaned"] += 1
            stats["matched"] += 1
            old_variants = [o for o in old_names if o != ping_name]
            if not old_variants:
                stats["same"] += 1
                continue
            stats["override"] += 1
            overrides.append({
                "ENG_name": eng,
                "pingstudio_name": ping_name,
                "old_variants": old_variants,
                "kind": "override",
            })
        doc = {
            "說明": f"{label}譯名覆寫表（使用者裁決 2026-12-27：全分類一律"
                    "使用 pingstudio 譯名，查不到保留 kiwee 譯名簡轉繁）。"
                    "以 ENG_name 對照；異體字已正規化；ping 多譯名取多數決；"
                    "尾隨括號註記與內嵌英文已清理（見 tools/make_overrides.py）。",
            "category": slug,
            "label": label,
            "tags": tags,
            "stats": dict(stats),
            "overrides": overrides,
        }
        (out / f"{slug}.json").write_text(
            json.dumps(doc, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        summary[slug] = dict(stats)
        print(slug, dict(stats))
    (out / "_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")


if __name__ == "__main__":
    main()
