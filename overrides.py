#!/usr/bin/env python3
"""全分類 pingstudio 譯名覆寫套用（使用者裁決 2026-12-27）。

覆寫表在 overrides/<category>.json（法術 spells.json 沿用試作裁決表）。
套用路徑（名稱優先於內文術語統一，術語已在轉換階段先套）：
1. name 欄位：以檔案所屬分類 + ENG_name 精確對照；檔案不屬任何分類時，
   ENG_name 在全分類映射唯一才套用，衝突（同英文名不同分類不同譯名）
   跳過並計數。
2. {@tag 名稱|...} 引用：以 tag 對應分類的舊名對照表替換名稱段與
   顯示段（精確相等才換）。
3. 中文 key（如 sources.json 以中文名為 key）：舊名全域映射唯一才換。
4. 內文完整名稱：舊名長度 >= 3、全域映射唯一、非鏈式舊名才換；
   單次掃描（長名優先）避免換入的新名被再次替換；新名內含舊名子字串時
   （如「大地之骨」含「地之骨」）以保護替代式避免重複加工。
   短名（<3 字，如「狼人」「金」）與通用詞不進內文替換，防誤傷；
   鏈式舊名（舊名同時是另一條覆寫的新名，如觸手/觸鬚互換、
   妖火/妖火術）只走 name/tag 精確路徑，不進內文/key/搜尋索引。
5. 搜尋索引（search/*.json）：cn/uu/n 精確舊名替換，u 的 URL 編碼
   名稱段解碼後替換再編碼（hash 連結須與覆寫後 name 一致）。
   另：名稱參照欄位（className/subclassShortName/altNames 等）精確舊名替換。

保護：ENG_name/source/definedInSource/translator/href 的值不處理。
"""
import collections
import json
import re
import urllib.parse
from pathlib import Path

PROTECTED_KEYS = {"ENG_name", "source", "definedInSource", "translator",
                  "href"}
NAME_REF_KEYS = {"className", "subclassShortName", "subclassName",
                 "raceName", "shortName", "baseName", "displayName",
                 "parentName", "altNames"}
# 內文通用詞防誤傷（長度 >=3 但屬一般詞彙，非專名）
BODY_SKIP = {"半位面", "工具熟練", "深淵語", "調查員", "無定形",
             "地精語", "穴蜥人語"}

# data/ 相對路徑 -> 分類（name 欄位精確對照用）
FILE_CATEGORY = [
    (re.compile(r"^bestiary/"), "bestiary"),
    (re.compile(r"^spells/"), "spells"),
    (re.compile(r"^class/"), "class"),
    (re.compile(r"^items\.json$"), "items"),
    (re.compile(r"^items-base\.json$"), "items-base"),
    (re.compile(r"^magicvariants\.json$"), "items"),
    (re.compile(r"^races\.json$"), "races"),
    (re.compile(r"^feats\.json$"), "feats"),
    (re.compile(r"^backgrounds\.json$"), "backgrounds"),
    (re.compile(r"^optionalfeatures\.json$"), "optionalfeatures"),
    (re.compile(r"^conditionsdiseases\.json$"), "conditionsdiseases"),
    (re.compile(r"^deities\.json$"), "deities"),
    (re.compile(r"^objects\.json$"), "objects"),
    (re.compile(r"^vehicles\.json$"), "vehicles"),
    (re.compile(r"^trapshazards\.json$"), "trapshazards"),
    (re.compile(r"^rewards\.json$"), "rewards"),
    (re.compile(r"^actions\.json$"), "actions"),
    (re.compile(r"^languages\.json$"), "languages"),
    (re.compile(r"^charcreationoptions\.json$"), "charcreationoptions"),
    (re.compile(r"^cultsboons\.json$"), "cultsboons"),
    (re.compile(r"^psionics\.json$"), "psionics"),
    (re.compile(r"^variantrules\.json$"), "variantrules"),
    # fluff / foundry 衍生檔歸回原分類
    (re.compile(r"^(?:fluff|foundry)-bestiary"), "bestiary"),
    (re.compile(r"^(?:fluff|foundry)-items"), "items"),
    (re.compile(r"^(?:fluff|foundry)-races"), "races"),
    (re.compile(r"^(?:fluff|foundry)-feats"), "feats"),
    (re.compile(r"^(?:fluff|foundry)-backgrounds"), "backgrounds"),
    (re.compile(r"^(?:fluff|foundry)-optionalfeatures"),
     "optionalfeatures"),
    (re.compile(r"^(?:fluff|foundry)-conditions"), "conditionsdiseases"),
    (re.compile(r"^(?:fluff|foundry)-deities"), "deities"),
    (re.compile(r"^(?:fluff|foundry)-objects"), "objects"),
    (re.compile(r"^(?:fluff|foundry)-vehicles"), "vehicles"),
    (re.compile(r"^(?:fluff|foundry)-trapshazards"), "trapshazards"),
    (re.compile(r"^(?:fluff|foundry)-rewards"), "rewards"),
    (re.compile(r"^(?:fluff|foundry)-actions"), "actions"),
    (re.compile(r"^(?:fluff|foundry)-languages"), "languages"),
    (re.compile(r"^(?:fluff|foundry)-charcreationoptions"),
     "charcreationoptions"),
    (re.compile(r"^(?:fluff|foundry)-psionics"), "psionics"),
    (re.compile(r"^(?:fluff|foundry)-spells"), "spells"),
    (re.compile(r"^(?:fluff|foundry)-class"), "class"),
]

TAG_RE = re.compile(r"\{@(\w+)\s+([^{}]*)\}")
TAG_SPAN = re.compile(r"(\{@[^{}]*\})")


class Overrides:
    def __init__(self, overrides_dir: Path):
        self.by_cat_eng = {}          # cat -> ENG -> ping
        self.variant_by_cat = {}      # cat -> old -> ping（分類內唯一）
        self.tag_category = {}        # tag -> cat
        self.tables = {}
        global_old = collections.defaultdict(set)
        targets = set()
        for f in sorted(Path(overrides_dir).glob("*.json")):
            if f.name.startswith("_"):
                continue
            doc = json.loads(f.read_text(encoding="utf-8"))
            cat = doc["category"]
            self.tables[cat] = doc
            self.by_cat_eng[cat] = {}
            cat_old = collections.defaultdict(set)
            for o in doc["overrides"]:
                self.by_cat_eng[cat][o["ENG_name"]] = o["pingstudio_name"]
                targets.add(o["pingstudio_name"])
                for v in o["old_variants"]:
                    if v != o["pingstudio_name"]:
                        cat_old[v].add(o["pingstudio_name"])
                        global_old[v].add(o["pingstudio_name"])
            self.variant_by_cat[cat] = {
                v: next(iter(ps)) for v, ps in cat_old.items()
                if len(ps) == 1}
            for tag in doc.get("tags", []):
                self.tag_category[tag] = cat
        # ENG 全域唯一映射（無分類檔案用）
        eng_global = collections.defaultdict(set)
        for cat, m in self.by_cat_eng.items():
            for eng, ping in m.items():
                eng_global[eng].add(ping)
        self.eng_unique = {e: next(iter(ps)) for e, ps in eng_global.items()
                           if len(ps) == 1}
        self.eng_collision = {e for e, ps in eng_global.items()
                              if len(ps) > 1}
        # 全域唯一舊名；鏈式舊名（同時是別人的新名）排除於模糊路徑
        self.global_variant = {
            v: next(iter(ps)) for v, ps in global_old.items()
            if len(ps) == 1 and v not in targets}
        self.chain_old = {v for v in global_old if v in targets}
        self.ambiguous_old = {v for v, ps in global_old.items()
                              if len(ps) > 1}
        # 內文替換：長度>=3、唯一、非鏈式、非通用詞
        body = {v: p for v, p in self.global_variant.items()
                if len(v) >= 3 and v not in BODY_SKIP}
        # 保護：新名內含舊名子字串時，新名本身列保護替代式（原樣保留）
        protect = {p for v, p in body.items() if v in p and v != p}
        alternatives = sorted(set(body) | protect, key=len, reverse=True)
        self.body_map = body
        self.body_re = re.compile(
            "|".join(re.escape(a) for a in alternatives)) if alternatives \
            else None
        self.stats = collections.Counter()
        self.body_counts = collections.Counter()
        self.name_counts = collections.Counter()

    def file_category(self, rel_path: str):
        for pat, cat in FILE_CATEGORY:
            if pat.search(rel_path):
                return cat
        return None

    def _fix_tag(self, m):
        tag, inner = m.group(1), m.group(2)
        cat = self.tag_category.get(tag)
        if not cat:
            return m.group(0)
        vmap = self.variant_by_cat.get(cat, {})
        parts = inner.split("|")
        changed = False
        for i, part in enumerate(parts):
            key = part.strip()
            if key in vmap:
                parts[i] = part.replace(key, vmap[key], 1)
                changed = True
                self.stats[f"tag_refs:{cat}"] += 1
        return "{@" + tag + " " + "|".join(parts) + "}" if changed \
            else m.group(0)

    def _fix_body(self, s):
        if not self.body_re:
            return s
        spans = TAG_SPAN.split(s)
        for i, part in enumerate(spans):
            if part.startswith("{@"):
                continue

            def sub(m):
                old = m.group(0)
                if old in self.body_map:
                    self.stats["body_replacements"] += 1
                    self.body_counts[old] += 1
                    return self.body_map[old]
                return old  # 保護的新名原樣
            spans[i] = self.body_re.sub(sub, part)
        return "".join(spans)

    def fix_string(self, s):
        s = TAG_RE.sub(self._fix_tag, s)
        return self._fix_body(s)

    def _exact_variant(self, s, min_len=2):
        """精確舊名（全域唯一、非鏈式）回傳新名，否則 None。
        搜尋索引欄位本身即名稱，允許單字舊名（如隼->獵鷹）。"""
        if len(s) >= min_len and s in self.global_variant:
            return self.global_variant[s]
        return None

    def _search_name(self, name):
        """搜尋索引名稱：精確舊名優先；否則內文替換後再查一次
        （如 cn 以太化之油 經法術舊名內文替換變跨入乙太界之油，
        須再對照物品覆寫表得乙太化之油，hash 才與 data name 一致）。"""
        nv = self._exact_variant(name, min_len=1)
        if nv:
            return nv
        body = self._fix_body(name)
        if body != name:
            return self._exact_variant(body, min_len=1) or body
        return None

    def walk(self, obj, category=None, key=None, in_search=False):
        if isinstance(obj, dict):
            eng = obj.get("ENG_name")
            new = {}
            for k, v in obj.items():
                nk = k
                if len(k) >= 2 and k in self.global_variant:
                    nk = self.global_variant[k]
                    self.stats["keys_replaced"] += 1
                if k == "name" and isinstance(eng, str) \
                        and isinstance(v, str):
                    ping = None
                    if category:
                        # 有分類的檔案只用該分類覆寫表，不跨分類套用
                        # （如 languages 的地精語不可套 bestiary 的地精）
                        ping = self.by_cat_eng.get(category, {}).get(eng)
                    elif eng in self.eng_unique:
                        ping = self.eng_unique[eng]
                    elif eng in self.eng_collision:
                        self.stats["name_collision_skipped"] += 1
                    if ping is not None:
                        if ping != v:
                            self.stats["name_fields"] += 1
                            self.name_counts[category or "(global)"] += 1
                        new[nk] = ping
                        continue
                    # 未覆寫的 name 不走內文替換，避免跨分類誤傷
                    # （如 languages 的地精語被 races 舊名表改成地精）
                    new[nk] = v
                    continue
                if k == "name" and isinstance(v, str):
                    # 無 ENG_name 的 name 只修標記引用，不走內文替換
                    new[nk] = TAG_RE.sub(self._fix_tag, v)
                    continue
                if k in PROTECTED_KEYS:
                    new[nk] = v
                    continue
                if in_search and k in ("cn", "n") and isinstance(v, str):
                    nv = self._search_name(v)
                    if nv:
                        self.stats[f"search_{k}"] += 1
                        new[nk] = nv
                        continue
                if in_search and k == "uu" and isinstance(v, str):
                    name, sep, rest = v.partition("|")
                    nv = self._search_name(name)
                    if nv:
                        self.stats["search_uu"] += 1
                        new[nk] = nv + sep + rest
                        continue
                if in_search and k == "u" and isinstance(v, str):
                    dec = urllib.parse.unquote(v)
                    if "_" in dec:
                        name, _, src = dec.rpartition("_")
                        nv = self._search_name(name)
                        if nv:
                            self.stats["search_u"] += 1
                            new[nk] = urllib.parse.quote(
                                nv + "_" + src, safe="")
                            continue
                if k in NAME_REF_KEYS and isinstance(v, str):
                    nv = self._exact_variant(v)
                    if nv:
                        self.stats["name_ref_fields"] += 1
                        new[nk] = nv
                        continue
                new[nk] = self.walk(v, category, k, in_search)
            return new
        if isinstance(obj, list):
            return [self.walk(v, category, key, in_search) for v in obj]
        if isinstance(obj, str):
            if key in NAME_REF_KEYS:
                nv = self._exact_variant(obj)
                if nv:
                    self.stats["name_ref_fields"] += 1
                    return nv
            return self.fix_string(obj)
        return obj

    def apply_to_site(self, site: Path):
        site = Path(site)
        for root_name in ("data", "search"):
            root = site / root_name
            if not root.exists():
                continue
            for f in sorted(root.rglob("*.json")):
                rel = f.relative_to(site / "data").as_posix() \
                    if root_name == "data" else ""
                category = self.file_category(rel) if rel else None
                data = json.loads(f.read_text(encoding="utf-8"))
                out = self.walk(data, category,
                                in_search=(root_name == "search"))
                f.write_text(json.dumps(out, ensure_ascii=False,
                                        indent="\t") + "\n",
                             encoding="utf-8")
                self.stats["files"] += 1
        return {
            "stats": dict(self.stats),
            "name_fields_by_category": dict(self.name_counts),
            "body_top": self.body_counts.most_common(30),
            "body_counts": dict(self.body_counts),
            "chain_old_excluded": sorted(self.chain_old),
            "ambiguous_old_excluded": sorted(self.ambiguous_old),
        }
