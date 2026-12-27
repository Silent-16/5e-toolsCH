#!/usr/bin/env python3
"""5e-toolsCH 全站建置：upstream（tjliqy/5etools-cn cn2.0）-> 繁中站。

流程：複製精簡檔案集 -> 轉換 data/search JSON、js、HTML ->
全分類 pingstudio 譯名覆寫（overrides/*.json，見 overrides.py）->
設定（zh-Hant 預設、圖片直連 5e.tools）-> 移除 donate/ICP/kiwee
canonical、停用 Service Worker injector、首頁加非官方聲明 ->
零殘留閘門（validate.py 對 data + search），不過即以非零碼結束。

用法：
  python3 build_site.py --upstream upstream --out _site
（--upstream 預設 ./upstream，--out 預設 ./_site，
  --summary 可指定建置摘要 JSON 路徑）
"""
import argparse
import collections
import json
import re
import shutil
import sys
import urllib.request
from pathlib import Path

from convert import Converter
from overrides import Overrides
from validate import validate_dir

BASE = Path(__file__).parent
UP = BASE / "upstream"
SITE = BASE / "_site"

EXCLUDE_DIRS = {".git", ".github", ".zcode", "data-bak", "docs", "node",
                "test", "scss", "codex-skills", "spellcheck",
                "edge-functions", "urls"}
EXCLUDE_FILES = {
    "Dockerfile", "edgeone.json", "package.json", "package-lock.json",
    "eslint.config.mjs", "cspell.json", "prepros-6.config", "SVGs.zip",
    "favicon_source_files.zip", "test_data.out", "llms.txt", "llms-full.txt",
    "baidu_verify_codeva-6S5E9a9Ngg.html", "sw-template.js",
    # 使用者裁決 2026-12-27：刪除壞掉的「D&D 5e 新人科普指南」
    # homebrew（likoko 漫畫），首頁入口與索引引用一併移除（patch_site）
    "likoko; DND5e新人科普漫画.json",
    "sw-injector-template.js", "ab7ccd1857688ba6cb7b8538e33c3307.txt",
}
EXCLUDE_SUFFIXES = {".md", ".py", ".zip"}


def copy_slim():
    if SITE.exists():
        shutil.rmtree(SITE)
    copied = 0
    for f in sorted(UP.rglob("*")):
        rel = f.relative_to(UP)
        if any(part in EXCLUDE_DIRS for part in rel.parts):
            continue
        if f.is_dir():
            continue
        if f.name in EXCLUDE_FILES or f.suffix in EXCLUDE_SUFFIXES:
            continue
        if f.name.startswith("."):
            continue
        dst = SITE / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, dst)
        copied += 1
    return copied


def make_converter():
    terms_doc = json.loads((BASE / "terms.json").read_text(encoding="utf-8"))
    return Converter(
        {t["from"]: t["to"] for t in terms_doc["terms"]},
        protected_phrases=[p["phrase"]
                           for p in terms_doc.get("protected_phrases", [])],
        context_rules=terms_doc.get("context_rules", []),
        global_terms=[(g["from"], g["to"])
                      for g in terms_doc.get("global_terms", [])],
    )


def convert_json_tree(conv, root: Path):
    stats = collections.Counter()
    for f in sorted(root.rglob("*.json")):
        before = dict(conv.stats)
        data = json.loads(f.read_text(encoding="utf-8"))
        converted = conv.walk(data)
        f.write_text(json.dumps(converted, ensure_ascii=False, indent="\t")
                     + "\n", encoding="utf-8")
        stats["files"] += 1
    return stats


def convert_text_files(conv, patterns):
    files = []
    for pat in patterns:
        files += sorted(SITE.glob(pat))
    changed = 0
    for f in files:
        text = f.read_text(encoding="utf-8", errors="strict")
        out = conv.convert_text(text)
        if out != text:
            f.write_text(out, encoding="utf-8")
            changed += 1
    return {"files": len(files), "changed": changed}


DISCLAIMER_HTML = """
\t\t<h3>關於本站（5e-toolsCH）</h3>
\t\t<p>5e-toolsCH 是 5etools 中文站（5e.kiwee.top）的繁體中文改版，由愛好者以簡轉繁加術語對照方式製作，非商業、無廣告、不收贊助。</p>
\t\t<p><i>This site is unofficial Fan Content permitted under the Fan Content Policy. Not approved/endorsed by Wizards. Portions of the materials used are property of Wizards of the Coast. ©Wizards of the Coast LLC.</i></p>
\t\t<p>原文版權屬 Wizards of the Coast 所有。中文譯文來源為 5etools 中文站（kiwee）漢化組與共庫成員及原譯者，依 <a href="https://creativecommons.org/licenses/by-nc-sa/4.0/" rel="noopener noreferrer">CC BY-NC-SA 4.0</a> 授權使用與分享；程式碼依 MIT 授權。</p>
\t\t<p>內容警告：本站含有大量機器翻譯內容，使用時請自行鑑別，或僅使用已校對的部分（資料卡未顯示「⚠️機翻」者為已校對）。</p>
\t\t<p>如有侵權疑慮或下架要求，請至 <a href="https://github.com/Silent-16/5e-toolsCH/issues" rel="noopener noreferrer">GitHub Issues</a> 聯絡站長。收到通知後將配合移除。</p>
"""


def patch_site():
    notes = collections.Counter()
    # 設定：圖片直連、預設語言
    utils = SITE / "js/utils.js"
    t = utils.read_text(encoding="utf-8")
    assert 'DEPLOYED_IMG_ROOT = "/img/"' in t
    utils.write_text(t.replace('DEPLOYED_IMG_ROOT = "/img/"',
                               'DEPLOYED_IMG_ROOT = "https://5e.tools/img/"'),
                     encoding="utf-8")
    notes["img_root"] += 1
    locale = SITE / "js/locale.js"
    t = locale.read_text(encoding="utf-8")
    assert 'DEFAULT_LANGUAGE = "zh_CN"' in t
    t = t.replace('DEFAULT_LANGUAGE = "zh_CN"',
                  'DEFAULT_LANGUAGE = "zh-Hant"')
    t = t.replace('"zh": "zh_CN"', '"zh": "zh-Hant"')
    locale.write_text(t, encoding="utf-8")
    notes["default_lang"] += 1

    # HTML：lang、canonical/og kiwee、ICP 備案、SW injector
    for f in sorted(SITE.rglob("*.html")):
        t = f.read_text(encoding="utf-8")
        orig = t
        t = t.replace('lang="zh-CN"', 'lang="zh-Hant"')
        t = t.replace('"inLanguage":"zh-CN"', '"inLanguage":"zh-Hant"')
        t = re.sub(r'<link rel="canonical" href="https://5e\.kiwee\.top[^"]*">\n?', "", t)
        t = re.sub(r'<meta property="og:url" content="https://5e\.kiwee\.top[^"]*">\n?', "", t)
        t = t.replace("https://5e.kiwee.top/", "./")
        t = re.sub(r'<span id="icp-beian"[^>]*>.*?</script>', "", t, flags=re.S)
        t = re.sub(r'\s*<script type="text/javascript" src="sw-injector\.js"></script>', "", t)
        if t != orig:
            f.write_text(t, encoding="utf-8")
            notes["html_patched"] += 1

    # 首頁：移除 support banner 與 donate 區、加聲明
    idx = SITE / "index.html"
    t = idx.read_text(encoding="utf-8")
    t2 = re.sub(r'\s*<section class="home__support-banner">.*?</section>',
                "", t, flags=re.S)
    notes["support_banner_removed"] += (t2 != t)
    t = t2
    t2 = re.sub(r'\s*<h3 id="donate">.*?<div class="mb-2" id="wrp-donate"></div>',
                "", t, flags=re.S)
    notes["donate_section_removed"] += (t2 != t)
    t = t2
    # 術語庫 promo 標題指向 kiwee，改為站內相對連結已由上面處理；保留內容
    if "關於本站（5e-toolsCH）" not in t:
        t = t.replace("<h3>重要！內容警告！</h3>",
                      DISCLAIMER_HTML + "\n\t\t<h3>重要！內容警告！</h3>", 1)
        notes["disclaimer_added"] += 1
    # 站名（使用者裁決 2026-12-27）：5e-toolsCH
    t = re.sub(r"<title>[^<]*</title>",
               "<title>5e-toolsCH - 龍與地下城繁體中文資料站</title>", t, count=1)
    t = t.replace('<meta property="og:site_name" content="5etools">',
                  '<meta property="og:site_name" content="5e-toolsCH">')
    notes["site_name"] += 1
    idx.write_text(t, encoding="utf-8")

    # js/index.js：移除捐贈渲染（支付寶/微信/愛發電 QR 與 Patreon 註解）
    f = SITE / "js/index.js"
    t = f.read_text(encoding="utf-8")
    t2 = re.sub(r'\n\t\tconst AFDIAN_URL = "";', "", t)
    t2 = re.sub(r'\n\t\tveEs\(`#wrp-donate`\).*?\n\t\t\t`\);', "", t2,
                flags=re.S)
    t2 = re.sub(r'\n\t\t// es\(`#wrp-patreon`\)\n\t\t//[^\n]*', "", t2)
    notes["index_js_donate_removed"] += ("wrp-donate" in t
                                         and "wrp-donate" not in t2)
    f.write_text(t2, encoding="utf-8")
    # 殘留 kiwee 網址修正：分享連結改用本站 origin、隱私政策站名
    f = SITE / "js/utils.js"
    t = f.read_text(encoding="utf-8")
    t = t.replace("`https://5e.kiwee.top#/${spl[spl.length - 1]}`",
                  "`${window.location.origin}${window.location.pathname}#/${spl[spl.length - 1]}`")
    f.write_text(t, encoding="utf-8")
    f = SITE / "privacy-policy.html"
    if f.exists():
        t = f.read_text(encoding="utf-8")
        f.write_text(t.replace("（5e.kiwee.top）", "（5e-toolsCH）"),
                     encoding="utf-8")
    f = SITE / "js/dmscreen/panels/dmscreen-panelapp-notebox.js"
    if f.exists():
        t = f.read_text(encoding="utf-8")
        f.write_text(t.replace("{@link https://5e.kiwee.top}",
                               "{@link https://silent-16.github.io/5e-toolsCH}"),
                     encoding="utf-8")
    notes["kiwee_url_fixed"] += 1
    # 刪除 likoko 新人科普 homebrew：首頁 promo 入口、homebrew 索引、
    # 搜尋索引引用（檔案本身已在 copy_slim 排除）
    idx = SITE / "index.html"
    t = idx.read_text(encoding="utf-8")
    t2 = re.sub(r'\s*<a class="home__promo-banner"[^>]*likoko[^>]*>.*?</a>',
                "", t, flags=re.S)
    notes["likoko_promo_removed"] += (t2 != t)
    idx.write_text(t2, encoding="utf-8")
    hb = SITE / "homebrew/index.json"
    if hb.exists():
        doc = json.loads(hb.read_text(encoding="utf-8"))
        before = len(doc.get("toImport", []))
        doc["toImport"] = [x for x in doc.get("toImport", [])
                           if "likoko" not in x]
        notes["likoko_homebrew_index_removed"] += \
            before - len(doc["toImport"])
        hb.write_text(json.dumps(doc, ensure_ascii=False, indent="\t")
                      + "\n", encoding="utf-8")
    for f in sorted((SITE / "search").glob("*.json")):
        doc = json.loads(f.read_text(encoding="utf-8"))
        changed = False
        for k, v in list(doc.items()):
            if isinstance(v, list):
                kept = [x for x in v if "likoko" not in json.dumps(
                    x, ensure_ascii=False).lower()
                    and "popularscience" not in json.dumps(
                        x, ensure_ascii=False).lower()]
                if len(kept) != len(v):
                    doc[k] = kept
                    changed = True
                    notes["likoko_search_refs_removed"] += len(v) - len(kept)
        if changed:
            f.write_text(json.dumps(doc, ensure_ascii=False,
                                    indent="\t") + "\n",
                         encoding="utf-8")
    # navigation：移除支持本站入口
    f = SITE / "js/navigation.js"
    t = f.read_text(encoding="utf-8")
    t2 = re.sub(r'\n[^\n]*index\.html#donate[^\n]*', "", t)
    notes["nav_donate_removed"] += t.count("index.html#donate") - t2.count("index.html#donate")
    f.write_text(t2, encoding="utf-8")
    return dict(notes)


# 譯者署名（使用者裁決 2026-12-27：原譯者名放上去以示尊重）：
# cn2.0 repo 的 adventures/books translator 全是「机翻」，真譯者名只在
# kiwee 線上站資料（線上比公開 repo 新）。建置時抓 kiwee 公開 JSON，
# 只取 translator 欄位依 id 合併；譯者名是署名，原樣保留不轉換
# （比照「不全书」原則，validate.py 閘門跳過 translator 欄位）。
# 「机翻」「AI翻译」是狀態標籤非署名，轉繁體。抓取失敗不擋部署
# （維持 repo 原值），但摘要標記錯誤供事後檢查。
TRANSLATOR_LABELS = {"机翻": "機翻", "AI翻译": "AI翻譯"}
KIWEE_TRANSLATOR_FILES = (("adventures.json", "adventure"),
                          ("books.json", "book"))


def fetch_kiwee_translators(base_url):
    """回傳 {檔名: {id: translator}}；base_url 可為 https 或 file://。"""
    out = {}
    for fname, prop in KIWEE_TRANSLATOR_FILES:
        url = base_url.rstrip("/") + "/" + fname
        req = urllib.request.Request(
            url, headers={"User-Agent": "5e-toolsCH build (translator "
                                        "attribution merge)"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            doc = json.loads(resp.read().decode("utf-8"))
        out[fname] = {x["id"]: x["translator"] for x in doc[prop]
                      if x.get("id") and x.get("translator")}
    return out


def merge_translators(base_url):
    stats = collections.Counter()
    try:
        kiwee = fetch_kiwee_translators(base_url)
    except Exception as e:  # 抓不到就維持原值，不擋部署
        print(f"WARNING translator merge skipped: {e}", file=sys.stderr)
        return {"error": str(e)}
    for fname, prop in KIWEE_TRANSLATOR_FILES:
        path = SITE / "data" / fname
        doc = json.loads(path.read_text(encoding="utf-8"))
        seen = set()
        for entry in doc[prop]:
            stats[f"{fname}_total"] += 1
            name = kiwee[fname].get(entry.get("id"))
            if name is None:
                stats[f"{fname}_unmatched"] += 1
                continue
            seen.add(entry["id"])
            if name in TRANSLATOR_LABELS:
                entry["translator"] = TRANSLATOR_LABELS[name]
                stats[f"{fname}_label"] += 1
            else:
                entry["translator"] = name  # 署名原樣保留
                stats[f"{fname}_restored"] += 1
        stats[f"{fname}_kiwee_only"] = len(kiwee[fname]) - len(seen)
        path.write_text(json.dumps(doc, ensure_ascii=False, indent="\t")
                        + "\n", encoding="utf-8")
    return dict(stats)


def main():
    global UP, SITE
    ap = argparse.ArgumentParser()
    ap.add_argument("--upstream", default=str(BASE / "upstream"))
    ap.add_argument("--out", default=str(BASE / "_site"))
    ap.add_argument("--summary", default=None)
    ap.add_argument("--kiwee-data-url", default="https://5e.kiwee.top/data",
                    help="譯者署名來源（kiwee 線上 data 目錄）")
    args = ap.parse_args()
    UP = Path(args.upstream)
    SITE = Path(args.out)
    if not UP.exists():
        print(f"upstream not found: {UP}", file=sys.stderr)
        return 2
    copied = copy_slim()
    print("copied", copied, flush=True)
    conv = make_converter()
    s1 = convert_json_tree(conv, SITE / "data")
    print("data", s1, conv.stats, flush=True)
    s2 = convert_json_tree(conv, SITE / "search")
    print("search", s2, flush=True)
    for extra in ("homebrew/index.json", "prerelease/index.json"):
        p = SITE / extra
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            p.write_text(json.dumps(conv.walk(data), ensure_ascii=False,
                                    indent="\t") + "\n", encoding="utf-8")
    s3 = convert_text_files(conv, ["js/**/*.js", "*.html", "*/index.html",
                                   "search/*.html"])
    print("text", s3, flush=True)
    print("term_hits", json.dumps(conv.stats["term_hits"],
                                  ensure_ascii=False), flush=True)
    print("tags", conv.stats["tags_before"], conv.stats["tags_after"],
          "hanzi_before", conv.stats["hanzi_before"],
          "strings", conv.stats["strings_converted"],
          "keys", conv.stats["keys_converted"], flush=True)
    ov = Overrides(BASE / "overrides").apply_to_site(SITE)
    print("overrides", json.dumps(ov["stats"], ensure_ascii=False),
          flush=True)
    print("name_fields_by_category",
          json.dumps(ov["name_fields_by_category"], ensure_ascii=False),
          flush=True)
    notes = patch_site()
    print("patch", notes, flush=True)
    translators = merge_translators(args.kiwee_data_url)
    print("translators", json.dumps(translators, ensure_ascii=False),
          flush=True)
    # 閘門：data + search（零殘留，不過即失敗）
    validation = {}
    for name in ("data", "search"):
        val = validate_dir(SITE / name)
        validation[name] = val
        print(f"validate[{name}]", json.dumps(val, ensure_ascii=False),
              flush=True)
    summary = {"copied": copied, "convert_stats": conv.stats,
               "overrides": ov, "patch": notes,
               "translators": translators, "validation": validation}
    if args.summary:
        Path(args.summary).write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
    if not all(v["passed"] for v in validation.values()):
        print("VALIDATION GATE FAILED", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
