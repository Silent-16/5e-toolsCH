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

6. _copy 參照欄位（_mod 的 names / replaceArr 的 replace / _copy.name）：
   只做精確舊名對照，不走內文替換——內文替換會把參照名改成與
   本體條目不一致的名字（如 races 的治癒之觸->醫療之觸誤改怪物
   action 參照），而短名（連線/爪擊/巨棒，<3 字）與通用詞
   （無定形）又被內文規則跳過，兩者都會讓 _copy 解析 throw、
   整頁列表空白。套用後另有 repair_copy_refs 修復道：以實際資料
   本體條目為準校正參照名（歧義舊名以本體實際存在的子條目名為準）。

7. statblock 嵌入參照（book/adventure 內的 {"type":"statblock",
   "tag":..., "name":...}）：name 以 tag 對應分類的覆寫表為準，
   不可用全域 ENG 唯一映射——同英文名在不同分類是不同實體
   （background Guard 警衛 vs creature Guard 衛兵、spell Command
   命令術 vs item Command 命令），全域映射會把參照名改成與本體
   不一致的名字，書籍頁嵌入區塊 Failed to load。套用後另有
   repair_embed_refs 修復道：以實際資料本體為準校正 statblock
   參照（ENG_name+source 對照本體 name，含上游本來就寫錯的
   Halfling 種族嵌入名半身人語）與 {@tag} 參照（原名解析不到
   本體、且候選名恰一能解析時才換，如魔契師->契術師、
   海軍->水手、鍊甲->鎖子甲）。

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

# 搜尋索引 c 分類代碼（Parser.CAT_ID_*）-> 覆寫分類
SEARCH_CAT = {
    1: "bestiary", 2: "spells", 3: "backgrounds", 4: "items",
    5: "class", 6: "conditionsdiseases", 7: "feats",
    8: "optionalfeatures", 9: "psionics", 10: "races", 11: "rewards",
    12: "variantrules", 14: "deities", 15: "objects",
    16: "trapshazards", 17: "trapshazards", 19: "cultsboons",
    20: "cultsboons", 21: "conditionsdiseases", 22: "optionalfeatures",
    23: "optionalfeatures", 27: "optionalfeatures",
    28: "optionalfeatures", 29: "optionalfeatures", 30: "class",
    31: "vehicles", 32: "optionalfeatures", 33: "optionalfeatures",
    34: "optionalfeatures", 37: "optionalfeatures",
    38: "optionalfeatures", 39: "optionalfeatures", 40: "class",
    41: "class", 42: "actions", 43: "languages",
    47: "charcreationoptions", 54: "items",
}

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
        # subclass 嵌入/引用參照的本體在 class 檔案（子職條目）
        self.tag_category.setdefault("subclass", "class")
        # 術語表（魔契師->契術師等）：{@tag} 參照名在轉換階段被保護
        # 不套術語，修復道以此產生候選名
        self.terms_map = {}
        terms_file = Path(overrides_dir).parent / "terms.json"
        if terms_file.exists():
            try:
                doc = json.loads(terms_file.read_text(encoding="utf-8"))
                self.terms_map = {t["from"]: t["to"]
                                  for t in doc.get("terms", [])}
            except Exception:
                pass
        self.all_old_candidates = {v: set(ps) for v, ps in global_old.items()}
        self.reverse_candidates = collections.defaultdict(set)
        for v, ps in global_old.items():
            for ping in ps:
                self.reverse_candidates[ping].add(v)
        self.by_cat_eng_lower = {
            cat: {e.lower(): ping for e, ping in m.items()}
            for cat, m in self.by_cat_eng.items()}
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
        vmap = dict(self.variant_by_cat.get(cat, {}))
        if cat == "items":
            # 基礎物品本體在 items-base.json、覆寫表分屬 items-base，
            # {@item 鍊甲|phb} 等參照的舊名只在該表（items 表優先）
            for v, p in self.variant_by_cat.get("items-base", {}).items():
                vmap.setdefault(v, p)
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

    def _exact_ref(self, s, category=None):
        """_copy 參照名精確對照：分類內舊名（含鏈式）優先，其次全域唯一。
        歧義舊名（如爪擊）回 None，留給 repair_copy_refs 以本體為準。"""
        if not isinstance(s, str) or len(s) < 2:
            return None
        if category:
            nv = self.variant_by_cat.get(category, {}).get(s)
            if nv:
                return nv
        return self.global_variant.get(s)

    def _search_name(self, name, cat=None, eng=None, is_hash_name=False):
        """搜尋索引名稱：與 data name 欄位的覆寫邏輯鏡像一致。

        is_hash_name（u/uu 的名稱段）且分類+英文名可查時，以
        by_cat_eng[cat][eng] 為準：查到 ping 名就用它，查不到就
        保留轉換後原名、不做舊名映射——舊名映射會誤傷同名異實體
        （如怪物 Sage 智者被背景 Sage 的覆寫改成學者、2024 改名
        Cultist Fanatic 被 Cult Fanatic 的舊名映射改成邪教狂信徒，
        但資料本體 name 並未覆寫，hash 就對不上）。

        其餘（cn/n 顯示名、多段 hash 的各段）：分類內精確舊名優先；
        否則內文替換後再查一次（如 cn 以太化之油 經法術舊名內文
        替換變跨入乙太界之油，須再對照物品覆寫表得乙太化之油）。
        只接受「內文替換後恰好是某條覆寫舊名」的結果；直接回傳
        body 會把複合名改成資料本體不存在的名字（如鳥羽人風舞術師
        -> 阿蘭寇拉鷹人風舞術師，本體仍為鳥羽人風舞術師）。"""
        if is_hash_name and cat and eng:
            # 物品搜尋條目含基礎物品（data 在 items-base.json，
            # 覆寫表分屬 items-base 分類），一併查
            for c in (cat, "items-base") if cat == "items" else (cat,):
                ping = self.by_cat_eng.get(c, {}).get(eng)
                if ping is None:
                    ping = self.by_cat_eng_lower.get(c, {}).get(
                        eng.lower())
                if ping is not None:
                    return ping
            return None
        if cat:
            vmap = self.variant_by_cat.get(cat, {})
            if name in vmap:
                return vmap[name]
            body = self._fix_body(name)
            if body != name:
                return vmap.get(body) or self._exact_variant(body,
                                                              min_len=1)
            return None
        nv = self._exact_variant(name, min_len=1)
        if nv:
            return nv
        body = self._fix_body(name)
        if body != name:
            return self._exact_variant(body, min_len=1)
        return None

    def walk(self, obj, category=None, key=None, in_search=False):
        if isinstance(obj, dict):
            eng = obj.get("ENG_name")
            # 搜尋索引條目：c 分類代碼 + n 英文名（物品索引 n 為中文名，
            # 視為無英文名），供 _search_name 鏡像 data name 覆寫邏輯
            search_cat = SEARCH_CAT.get(obj.get("c")) if in_search else None
            search_eng = None
            if in_search and isinstance(obj.get("n"), str) \
                    and not re.search(r"[一-鿿;]", obj["n"]):
                search_eng = obj["n"]
            new = {}
            for k, v in obj.items():
                nk = k
                if len(k) >= 2 and k in self.global_variant:
                    nk = self.global_variant[k]
                    self.stats["keys_replaced"] += 1
                if k == "name" and isinstance(eng, str) \
                        and isinstance(v, str):
                    ping = None
                    # statblock 嵌入參照：以 tag 分類為準，不走全域
                    # ENG 映射（background Guard 不可套 creature 的
                    # 衛兵；無 tag 的 monsterFluff 嵌入屬 bestiary）
                    ref_cat = None
                    if obj.get("type") == "statblock":
                        ref_cat = self.tag_category.get(obj.get("tag"))
                        if ref_cat is None and obj.get("prop") in (
                                "monsterFluff", "monster"):
                            ref_cat = "bestiary"
                    if ref_cat:
                        ping = self.by_cat_eng.get(ref_cat, {}).get(eng)
                        if ping is None:
                            ping = self.by_cat_eng_lower.get(
                                ref_cat, {}).get(eng.lower())
                        if ping is None and ref_cat == "items":
                            ping = self.by_cat_eng.get(
                                "items-base", {}).get(eng)
                        if ping is not None:
                            if ping != v:
                                self.stats["name_fields"] += 1
                                self.name_counts[ref_cat] += 1
                            new[nk] = ping
                            continue
                        new[nk] = v
                        continue
                    if category:
                        # 有分類的檔案只用該分類覆寫表，不跨分類套用
                        # （如 languages 的地精語不可套 bestiary 的地精）
                        ping = self.by_cat_eng.get(category, {}).get(eng)
                        if ping is None:
                            # _copy.ENG_name 大小寫可能與本體不一致
                            # （Kuo-Toa vs Kuo-toa），精確查不到時不分大小寫
                            ping = self.by_cat_eng_lower.get(
                                category, {}).get(eng.lower())
                        if ping is None and key == "_copy":
                            # _copy.name 參照名：精確舊名對照兜底
                            # （只限 _copy 物件，一般 name 不跨分類套用）
                            ping = self._exact_ref(v, category)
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
                    nv = self._search_name(v, cat=search_cat)
                    if nv:
                        self.stats[f"search_{k}"] += 1
                        new[nk] = nv
                        continue
                if in_search and k == "uu" and isinstance(v, str):
                    name, sep, rest = v.partition("|")
                    nv = self._search_name(name, cat=search_cat,
                                           eng=search_eng,
                                           is_hash_name=True)
                    if nv:
                        self.stats["search_uu"] += 1
                        new[nk] = nv + sep + rest
                        continue
                if in_search and k in ("u", "uh") and isinstance(v, str):
                    # u/uh 是 percent-encoded hash，可能多段：
                    # u = 名稱_來源 / 特性_職業_來源_等級_來源；
                    # uh = 職業_來源,state:feature=s0-0。
                    # 逐段（以 _ , 切）精確舊名對照後，以 JS
                    # encodeURIComponent 格式重新編碼（小寫 hex）。
                    # 轉換階段已先把編碼內的簡體名轉繁（convert.py
                    # convert_pct_encoded），此處再套 pingstudio 譯名，
                    # hash 才與資料本體 name 一致。
                    dec = urllib.parse.unquote(v)
                    parts = re.split(r"([_,])", dec)
                    segs = [p for p in parts if p not in ("_", ",")]
                    # 名稱_來源（神祇為名稱_神系_來源）時第一段是實體名，
                    # 以分類+英文名查覆寫表，與 data name 鏡像一致；
                    # 多段（職業特性等）各段走分類內舊名對照
                    hash_name_seg = bool(search_cat and search_eng) and (
                        len(segs) == 2
                        or (search_cat == "deities" and len(segs) == 3))
                    changed = False
                    seg_ix = 0
                    for i, seg in enumerate(parts):
                        if seg in ("_", ",") or not seg:
                            continue
                        nv = self._search_name(
                            seg, cat=search_cat, eng=search_eng,
                            is_hash_name=hash_name_seg and seg_ix == 0)
                        seg_ix += 1
                        if nv and nv != seg:
                            parts[i] = nv
                            changed = True
                    encoded = "".join(
                        # state:feature=s0-0 等狀態段保持字面格式，
                        # 編碼冒號/等號會讓 JS hash 解析失效
                        seg if seg in ("_", ",") or "=" in seg else
                        urllib.parse.quote(seg, safe="-_.!~*'()").lower()
                        for seg in parts)
                    if changed:
                        self.stats[f"search_{k}"] += 1
                    new[nk] = encoded
                    continue
                if k == "names" and isinstance(v, (str, list)):
                    # _mod removeArr 參照名：精確對照，不走內文替換
                    def _fix_name_ref(x):
                        if isinstance(x, str):
                            nv = self._exact_ref(x, category)
                            if nv and nv != x:
                                self.stats["copy_ref_names"] += 1
                                return nv
                        return x
                    new[nk] = _fix_name_ref(v) if isinstance(v, str) \
                        else [_fix_name_ref(x) for x in v]
                    continue
                if k == "replace" and isinstance(v, str) \
                        and obj.get("mode") == "replaceArr":
                    # _mod replaceArr 參照名：精確對照，不走內文替換
                    nv = self._exact_ref(v, category)
                    if nv and nv != v:
                        self.stats["copy_ref_replace"] += 1
                        new[nk] = nv
                    else:
                        new[nk] = v
                    continue
                if k == "replace" and isinstance(v, str) \
                        and obj.get("mode") == "replaceTxt":
                    nv = self._exact_ref(v, category)
                    new[nk] = nv if nv else self.fix_string(v)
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

    def _ref_candidates(self, name, category=None):
        """參照名的可能正確寫法：舊->新、歧義全候選、新->舊（反向）、
        含後綴時（治癒之觸 (4/日)）對主名做同樣展開。"""
        out = set()
        def expand(n):
            out.add(n)
            if category:
                nv = self.variant_by_cat.get(category, {}).get(n)
                if nv:
                    out.add(nv)
            out.update(self.all_old_candidates.get(n, set()))
            out.update(self.reverse_candidates.get(n, set()))
            if n in self.global_variant:
                out.add(self.global_variant[n])
        expand(name)
        m = re.match(r"^(.+?)(\s*\(.*\)|\s*\{@.*\})$", name)
        if m:
            head, suffix = m.group(1), m.group(2)
            before = set(out)
            expand(head)
            for c in list(out):
                if c != head:
                    out.add(c + suffix)
            out |= before
        return out

    def repair_copy_refs(self, site: Path):
        """以實際資料為準校正 _copy 參照（_copy.name、_mod names、
        replaceArr replace）。參照名與本體子條目名不一致時 JS 解析
        會 throw，整頁列表空白；歧義舊名（爪擊->爪抓/爪抓攻擊）
        只有對照本體實際存在的子條目名才能定案。"""
        data_root = Path(site) / "data"
        docs = {}
        for f in sorted(data_root.rglob("*.json")):
            try:
                docs[f] = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
        tops = []  # (entry, file, collection)
        for f, d in docs.items():
            if isinstance(d, dict):
                for coll, v in d.items():
                    if isinstance(v, list):
                        for e in v:
                            if isinstance(e, dict) \
                                    and isinstance(e.get("name"), str) \
                                    and isinstance(e.get("source"), str):
                                tops.append((e, f, coll))
        index = {}
        def score(e):
            return (0 if "_copy" in e else 2) + sum(
                1 for prop in ("trait", "action", "reaction",
                               "legendary", "entries") if prop in e)
        for e, f, coll in tops:
            keys = [(coll, e["name"], e["source"])]
            if e.get("ENG_name"):
                keys.append((coll, e["ENG_name"].lower(), e["source"]))
            for key in keys:
                if key not in index or score(e) > score(index[key]):
                    index[key] = e
        def find_base(cp, coll):
            if cp.get("ENG_name"):
                b = index.get((coll, cp["ENG_name"].lower(),
                               cp.get("source")))
                if b is not None:
                    return b
            if cp.get("name"):
                return index.get((coll, cp["name"], cp.get("source")))
            return None
        def eff_names(entry, coll, prop, depth=0):
            v = entry.get(prop)
            names = [x.get("name") for x in v if isinstance(x, dict)] \
                if isinstance(v, list) else []
            cp = entry.get("_copy")
            if isinstance(cp, dict) and depth < 10:
                base = find_base(cp, coll)
                if base is not None and base is not entry:
                    names = eff_names(base, coll, prop, depth + 1) + names
                    mod = (cp.get("_mod") or {}).get(prop) \
                        if isinstance(cp.get("_mod"), dict) else None
                    if isinstance(mod, dict):
                        mod = [mod]
                    for op in mod or []:
                        if isinstance(op, dict) and op.get("mode") in \
                                ("removeArr", "replaceArr"):
                            ns = op.get("names") or op.get("replace")
                            ns = [ns] if isinstance(ns, str) else ns or []
                            names = [n for n in names if n not in ns]
            return names
        changed_files = set()
        unresolved = []
        base_not_found = []
        for e, f, coll in tops:
            cp = e.get("_copy")
            if not isinstance(cp, dict):
                continue
            if not cp.get("name") and not cp.get("ENG_name"):
                continue  # itemType abbreviation 型 _copy，非名稱參照
            rel = f.relative_to(data_root).as_posix()
            category = self.file_category(rel)
            base = find_base(cp, coll)
            if base is None:
                # 以候選名找本體（_copy.name 是舊名時）
                if cp.get("name"):
                    for cand in self._ref_candidates(cp["name"], category):
                        base = index.get((coll, cand, cp.get("source")))
                        if base is not None:
                            break
                if base is None:
                    base_not_found.append(
                        [rel, coll, e["name"], cp.get("ENG_name"),
                         cp.get("name"), cp.get("source")])
                    continue
            if cp.get("name") and cp["name"] != base["name"]:
                cp["name"] = base["name"]
                self.stats["copy_ref_base_name"] += 1
                changed_files.add(f)
            mod = cp.get("_mod")
            if not isinstance(mod, dict):
                continue
            for prop, ops in mod.items():
                if isinstance(ops, dict):
                    ops = [ops]
                if not isinstance(ops, list):
                    continue
                for op in ops:
                    if not isinstance(op, dict):
                        continue
                    if op.get("mode") == "removeArr" and "names" in op:
                        field, is_list = "names", True
                    elif op.get("mode") == "replaceArr" \
                            and isinstance(op.get("replace"), str):
                        field, is_list = "replace", False
                    else:
                        continue
                    have = eff_names(base, coll, prop)
                    raw = op[field]
                    names = [raw] if isinstance(raw, str) else list(raw)
                    fixed = []
                    for n in names:
                        if n in have:
                            fixed.append(n)
                            continue
                        cands = [c for c in
                                 self._ref_candidates(n, category)
                                 if c in have]
                        if len(cands) == 1:
                            fixed.append(cands[0])
                            self.stats["copy_ref_repaired"] += 1
                            changed_files.add(f)
                        else:
                            fixed.append(n)
                            unresolved.append(
                                [rel, coll, e["name"], prop,
                                 op.get("mode"), n, base["name"], have])
                    op[field] = fixed[0] if isinstance(raw, str) \
                        and not is_list else \
                        (fixed[0] if isinstance(raw, str) else fixed)
        for f in changed_files:
            f.write_text(json.dumps(docs[f], ensure_ascii=False,
                                    indent="\t") + "\n",
                         encoding="utf-8")
        self.stats["copy_ref_unresolved"] = len(unresolved)
        return {"unresolved": unresolved,
                "base_not_found": base_not_found,
                "changed_files": sorted(
                    str(f.relative_to(data_root)) for f in changed_files)}


    def repair_embed_refs(self, site: Path):
        """以實際資料本體為準校正嵌入參照：statblock 參照與
        {@tag 名稱|來源} 參照。參照名與本體 name 不一致時書籍頁
        嵌入區塊 Failed to load、引用 hover 也查不到。

        statblock：name+source 解析不到本體時，以 ENG_name+source
        （其次 ENG_name 全域唯一名）對照本體 name 校正。
        {@tag}：原名解析不到、且候選名（舊名對照/反向候選/術語表）
        恰一能以同分類+來源解析到本體時才換，避免誤傷上游本來
        就斷或同名異實體的參照。"""
        data_root = Path(site) / "data"
        docs = {}
        for f in sorted(data_root.rglob("*.json")):
            try:
                docs[f] = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
        # 本體索引（分類檔案內的 name+source 條目；items-base 併入 items）
        body_src = collections.defaultdict(set)   # (cat,name)->{source lower}
        body_eng_src = collections.defaultdict(set)  # (cat,eng,src)->{name}
        body_eng = collections.defaultdict(set)   # (cat,eng)->{name}
        base_item_names = set()
        variant_templates = []  # (namePrefix, nameSuffix, source)
        def index(o, cat):
            if isinstance(o, dict):
                n, s, e = o.get("name"), o.get("source"), o.get("ENG_name")
                if cat == "items-base" and isinstance(n, str) \
                        and isinstance(s, str):
                    base_item_names.add(n)
                inh = o.get("inherits")
                if isinstance(inh, dict) and isinstance(n, str) \
                        and isinstance(inh.get("source"), str):
                    # magicvariant 生成型物品：JS 以 namePrefix+
                    # 基礎物品名+nameSuffix 生成條目（如 +1 鎖子甲），
                    # 本體不在資料檔中，索引須自行生成
                    variant_templates.append(
                        (inh.get("namePrefix", ""),
                         inh.get("nameSuffix", ""), inh["source"]))
                    body_src[("items", n)].add(inh["source"].lower())
                if cat and isinstance(n, str) and isinstance(s, str) \
                        and o.get("type") != "statblock":
                    cats = [cat] + (["items"] if cat == "items-base"
                                    else [])
                    for c in cats:
                        body_src[(c, n)].add(s.lower())
                        if isinstance(e, str):
                            body_eng_src[(c, e.lower(), s.lower())].add(n)
                            body_eng[(c, e.lower())].add(n)
                for v in o.values():
                    index(v, cat)
            elif isinstance(o, list):
                for v in o:
                    index(v, cat)
        for f, d in docs.items():
            rel = f.relative_to(data_root).as_posix()
            index(d, self.file_category(rel))
        for prefix, suffix, vsrc in variant_templates:
            if not prefix and not suffix:
                continue
            for bn in base_item_names:
                body_src[("items", prefix + bn + suffix)].add(
                    vsrc.lower())

        def resolves(cat, name, source):
            srcs = body_src.get((cat, name))
            if not srcs:
                return False
            return not source or source.lower() in srcs

        changed_files = set()
        unresolved_sb = []
        unresolved_tag = 0
        repaired_tag = 0

        def fix_tag_str(s, rel):
            nonlocal unresolved_tag, repaired_tag
            def repl(m):
                nonlocal unresolved_tag, repaired_tag
                tag, inner = m.group(1), m.group(2)
                cat = self.tag_category.get(tag)
                if not cat:
                    return m.group(0)
                parts = inner.split("|")
                name = parts[0].strip()
                if not name or name.startswith("#"):
                    return m.group(0)
                # 來源段位置：deity 名稱|神系|來源；
                # classFeature/subclassFeature/subclass 名稱|職業|來源|...
                if tag in ("deity", "classFeature", "subclassFeature",
                           "subclass"):
                    source = parts[2].strip() if len(parts) > 2 else None
                else:
                    source = parts[1].strip() if len(parts) > 1 else None
                if resolves(cat, name, source or None):
                    return m.group(0)
                cands = set(self._ref_candidates(name, cat))
                if name in self.terms_map:
                    cands.add(self.terms_map[name])
                for src, dst in self.terms_map.items():
                    if src in name:
                        cands.add(name.replace(src, dst))
                if cat == "items":
                    nv = self.variant_by_cat.get(
                        "items-base", {}).get(name)
                    if nv:
                        cands.add(nv)
                # 複合名：舊名是參照名的子字串（+1 鍊甲、精金鍊甲衫），
                # 逐一試分類內舊名替換，仍須恰一候選能解析才套用
                vmaps = [self.variant_by_cat.get(cat, {})]
                if cat == "items":
                    vmaps.append(self.variant_by_cat.get(
                        "items-base", {}))
                for vmap in vmaps:
                    for old, new in vmap.items():
                        if len(old) >= 2 and old in name:
                            cands.add(name.replace(old, new))
                good = {c for c in cands if c != name
                        and resolves(cat, c, source or None)}
                if len(good) == 1:
                    new_name = next(iter(good))
                    parts[0] = parts[0].replace(name, new_name, 1)
                    repaired_tag += 1
                    self.stats["tag_ref_repaired"] += 1
                    changed_files.add(rel)
                    return "{@" + tag + " " + "|".join(parts) + "}"
                unresolved_tag += 1
                return m.group(0)
            return TAG_RE.sub(repl, s)

        def walk(o, rel):
            if isinstance(o, dict):
                if o.get("type") == "statblock":
                    cat = self.tag_category.get(o.get("tag"))
                    if cat is None and o.get("prop") in (
                            "monsterFluff", "monster"):
                        cat = "bestiary"
                    name, source, eng = (o.get("name"), o.get("source"),
                                         o.get("ENG_name"))
                    if cat and isinstance(name, str) \
                            and not resolves(cat, name, source):
                        fixed = None
                        if isinstance(eng, str):
                            names = set()
                            if source:
                                names = body_eng_src.get(
                                    (cat, eng.lower(), source.lower()),
                                    set())
                            if len(names) != 1:
                                names = body_eng.get(
                                    (cat, eng.lower()), set())
                            if len(names) == 1:
                                fixed = next(iter(names))
                        if fixed and fixed != name:
                            o["name"] = fixed
                            self.stats["statblock_ref_repaired"] += 1
                            changed_files.add(rel)
                        else:
                            unresolved_sb.append(
                                [rel.as_posix(), o.get("tag"), eng,
                                 name, source])
                for k, v in list(o.items()):
                    if isinstance(v, str) and "{@" in v:
                        nv = fix_tag_str(v, rel)
                        if nv != v:
                            o[k] = nv
                    else:
                        walk(v, rel)
            elif isinstance(o, list):
                for i, v in enumerate(o):
                    if isinstance(v, str) and "{@" in v:
                        nv = fix_tag_str(v, rel)
                        if nv != v:
                            o[i] = nv
                    else:
                        walk(v, rel)

        for f, d in docs.items():
            walk(d, f)
        for f in changed_files:
            f.write_text(json.dumps(docs[f], ensure_ascii=False,
                                    indent="\t") + "\n",
                         encoding="utf-8")
        self.stats["statblock_ref_unresolved"] = len(unresolved_sb)
        self.stats["tag_ref_unresolved"] = unresolved_tag
        return {"statblock_unresolved": unresolved_sb,
                "tag_repaired": repaired_tag,
                "tag_unresolved": unresolved_tag,
                "changed_files": sorted(
                    str(f.relative_to(data_root))
                    for f in changed_files)}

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
        repair = self.repair_copy_refs(site)
        embed_repair = self.repair_embed_refs(site)
        return {
            "copy_ref_repair": repair,
            "embed_ref_repair": embed_repair,
            "stats": dict(self.stats),
            "name_fields_by_category": dict(self.name_counts),
            "body_top": self.body_counts.most_common(30),
            "body_counts": dict(self.body_counts),
            "chain_old_excluded": sorted(self.chain_old),
            "ambiguous_old_excluded": sorted(self.ambiguous_old),
        }
