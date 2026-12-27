#!/usr/bin/env python3
"""5etools 簡體中文資料 → 繁體中文（台灣）轉換腳本。

做法：OpenCC s2twp（簡轉繁＋台灣用詞）為基礎，之後套用 terms.json 自訂術語表。
只轉 JSON 字串值；含中文的 key 一併轉（sources.json 以中文法術名為 key 查表，
不轉 key 會與轉換後的 name 對不上）。純 ASCII 的 key 不動。

保護規則（不轉換的內容）：
- PROTECTED_KEYS 的值：ENG_name（英文原名，之後全站對照與搜尋要用）、
  source / definedInSource（來源代碼如 PHB、XPHB）、translator（譯者署名，
  保留原樣以示出處）、href 子樹（圖片/檔案路徑）。
- 字串內的 URL、{@標記名：以 placeholder 保護。
  [[/指令 ...]] 指令段不整段保護：裡面有中文參數（如 skill=運動、力場）
  需要轉換，ASCII 參數 OpenCC 本來就不會動。
  標記內的中文引用名（如 {@spell 火球术|PHB} 的「火球术」）不在保護範圍，
  必須跟著轉，否則引用會指向不存在的名稱；| 之後的來源代碼是 ASCII，
  OpenCC 本來就不會動它。
- 純英文/數字字串 OpenCC 不會改變，無需特別處理。

用法：
  .venv/bin/python convert.py <輸入目錄或檔案> <輸出目錄> [--terms terms.json]
輸出目錄保持相對結構；同時印出統計 JSON（檔案數、轉換字串數、漢字數、
{@...} 標記數前後對照）。
"""
import argparse
import json
import re
import sys
import urllib.parse
from pathlib import Path

from opencc import OpenCC

# translator 不保護：值多為「机翻」等狀態標籤需轉繁；
# 譯者署名「不全书」由 convert_text 專名保護（裁決 3A 保留原名）。
PROTECTED_KEYS = {"ENG_name", "source", "definedInSource", "href"}

HANZI = re.compile(r"[一-鿿]")
TAG = re.compile(r"\{@[a-zA-Z]+")
# URL 不可吞入後接中文（上游常把連結與中文句子連寫，吞入會整段漏轉）
URL = re.compile(r"https?://[^\s\"'<>一-鿿]+")
BRACKET_CMD = re.compile(r"\[\[/[^\]]*\]\]")
PLACEHOLDER = "\uE000{}\uE001"


TAG_SPAN = re.compile(r"\{@[^{}]*\}")
# 搜尋索引 u/uh 欄位是 percent-encoded 的名稱 hash（如
# %e8%a1%8c%e5%9b%8a%e6%9e%9c%e5%86%bb_bgg = 行囊果冻_bgg），
# 編碼後沒有漢字，convert_text 會直接跳過，導致 hash 停在簡體名、
# 與轉換後的資料本體 name 對不上（DM 帷幕/全站搜尋導入失敗）。
PCT_RUN = re.compile(r"(?:%[0-9a-fA-F]{2})+")
# 與 JS encodeURIComponent 相同的 unreserved 集合（hash 由
# String.prototype.toUrlified = encodeURIComponent(...).toLowerCase() 生成）
QUOTE_SAFE = "-_.!~*'()"


class Converter:
    def __init__(self, terms, protected_phrases=(), context_rules=(),
                 global_terms=()):
        self.cc = OpenCC("s2twp")
        # 長詞優先，避免短詞先吃掉長詞的一部分
        self.terms = sorted(terms.items(), key=lambda kv: -len(kv[0]))
        # 專名保護：術語表不可誤傷（如生物名「亡靈靈魄」）
        self.protected_phrases = sorted(protected_phrases, key=len, reverse=True)
        self.global_terms = sorted(global_terms, key=lambda kv: -len(kv[0]))
        self.context_rules = [(re.compile(r["pattern"]), r["replace"])
                              for r in context_rules]
        self.stats = {
            "files": 0,
            "strings_converted": 0,
            "keys_converted": 0,
            "hanzi_before": 0,
            "tags_before": 0,
            "tags_after": 0,
            "term_hits": {},
        }

    def _apply_terms(self, part):
        for src, dst in self.terms:
            if src in part:
                self.stats["term_hits"][src] = (
                    self.stats["term_hits"].get(src, 0) + part.count(src))
                part = part.replace(src, dst)
        for pat, repl in self.context_rules:
            part, n = pat.subn(repl, part)
            if n:
                key = f"rule:{pat.pattern}"
                self.stats["term_hits"][key] = (
                    self.stats["term_hits"].get(key, 0) + n)
        return part

    def convert_text(self, text):
        if not HANZI.search(text):
            return text
        protected = []

        def stash(m):
            protected.append(m.group(0))
            return PLACEHOLDER.format(len(protected) - 1)

        out = URL.sub(stash, text)
        # 譯者署名保留簡體原名（裁決 3A），OpenCC 前先保護
        if "不全书" in out:
            out = out.replace("不全书",
                              PLACEHOLDER.format(len(protected)))
            protected.append("不全书")
        # {@標記名 是 ASCII，OpenCC 不會動它，不需保護；
        # 若先保護，之後 TAG_SPAN 就比對不到完整標記，術語會誤套進引用名。
        out = self.cc.convert(out)
        # 專名保護（OpenCC 轉完後才比對，此時已是繁體形）
        for phrase in self.protected_phrases:
            if phrase in out:
                out = out.replace(phrase, PLACEHOLDER.format(len(protected)))
                protected.append(phrase)
        # 術語表與語境規則只套用在 {@...} 標記之外：標記內是引用名，
        # 換掉會指向不存在的條目（如 {@creature 亡靈靈魄}）；法術引用名
        # 由覆寫流程依對照表同步更新。
        parts = TAG_SPAN.split(out)
        spans = TAG_SPAN.findall(out)
        # {@i}/{@b}/{@note}/{@tip} 內是散文不是引用名，術語表也要套
        # （如 {@i ...臭氣熏天...}），否則漏轉；引用類標記維持保護。
        spans = [self._apply_terms(s) if re.match(r"\{@(i|b|note|tip)\s", s)
                 else s for s in spans]
        for i, part in enumerate(parts):
            for src, dst in self.terms:
                if src in part:
                    self.stats["term_hits"][src] = (
                        self.stats["term_hits"].get(src, 0) + part.count(src)
                    )
                    part = part.replace(src, dst)
            for pat, repl in self.context_rules:
                part, n = pat.subn(repl, part)
                if n:
                    key = f"rule:{pat.pattern}"
                    self.stats["term_hits"][key] = (
                        self.stats["term_hits"].get(key, 0) + n)
            parts[i] = part
        out = parts[0]
        for span, part in zip(spans, parts[1:]):
            out += span + part
        for i, orig in enumerate(protected):
            out = out.replace(PLACEHOLDER.format(i), orig)
        # 全域安全詞：非引用名，巢狀標記內散文也要套（如臭氣熏天）
        for src, dst in self.global_terms:
            if src in out:
                self.stats["term_hits"][src] = (
                    self.stats["term_hits"].get(src, 0) + out.count(src))
                out = out.replace(src, dst)
        return out

    def convert_pct_encoded(self, text):
        """percent-encoded 字串：逐段解碼、轉換、再編碼回 hash 格式。
        只處理解碼後含漢字的段落；分隔符（_ , 等字面字元）原樣保留。"""
        def repl(m):
            decoded = urllib.parse.unquote(m.group(0))
            if not HANZI.search(decoded):
                return m.group(0)
            converted = self.convert_text(decoded)
            self.stats["pct_strings_converted"] = (
                self.stats.get("pct_strings_converted", 0) + 1)
            return urllib.parse.quote(
                converted, safe=QUOTE_SAFE).lower()
        return PCT_RUN.sub(repl, text)

    def walk(self, obj, key=None):
        if isinstance(obj, dict):
            new = {}
            for k, v in obj.items():
                nk = k
                if HANZI.search(k):
                    nk = self.convert_text(k)
                    if nk != k:
                        self.stats["keys_converted"] += 1
                new[nk] = v if k in PROTECTED_KEYS else self.walk(v, k)
            return new
        if isinstance(obj, list):
            return [self.walk(v, key) for v in obj]
        if isinstance(obj, str):
            self.stats["hanzi_before"] += len(HANZI.findall(obj))
            self.stats["tags_before"] += obj.count("{@")
            out = self.convert_text(obj)
            if "%" in out:
                out = self.convert_pct_encoded(out)
            if out != obj:
                self.stats["strings_converted"] += 1
            self.stats["tags_after"] += out.count("{@")
            return out
        return obj

    def convert_file(self, src: Path, dst: Path):
        data = json.loads(src.read_text(encoding="utf-8"))
        converted = self.walk(data)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(
            json.dumps(converted, ensure_ascii=False, indent="\t") + "\n",
            encoding="utf-8",
        )
        self.stats["files"] += 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("output")
    ap.add_argument("--terms", default=str(Path(__file__).with_name("terms.json")))
    args = ap.parse_args()

    terms_doc = json.loads(Path(args.terms).read_text(encoding="utf-8"))
    terms = {t["from"]: t["to"] for t in terms_doc["terms"]}
    conv = Converter(
        terms,
        protected_phrases=[p["phrase"]
                           for p in terms_doc.get("protected_phrases", [])],
        context_rules=terms_doc.get("context_rules", []),
        global_terms=[(g["from"], g["to"])
                      for g in terms_doc.get("global_terms", [])],
    )

    src = Path(args.input)
    dst = Path(args.output)
    if src.is_dir():
        files = sorted(src.rglob("*.json"))
        for f in files:
            conv.convert_file(f, dst / f.relative_to(src))
    else:
        conv.convert_file(src, dst / src.name)

    print(json.dumps(conv.stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.exit(main())
