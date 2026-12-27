# 5e-toolsCH

5etools 中文站（[5e.kiwee.top](https://5e.kiwee.top/)）的繁體中文改版，
供台灣 D&D 玩家查資料用。非商業、無廣告、不收贊助。

網站：<https://silent-16.github.io/5e-toolsCH>

## 這是什麼

上游是 [tjliqy/5etools-cn](https://github.com/tjliqy/5etools-cn)（cn2.0 分支，
簡體中文，含 5e 2024／5.5e 資料）。本站不直接存放上游內容，而是用本 repo
的腳本在建置時把上游轉成繁體中文：

- OpenCC 簡轉繁（台灣用詞）＋自訂術語表（`terms.json`，如魔契師→契術師、
  咒喚→召喚、亡靈→不死生物）
- 全分類譯名覆寫為台灣社群慣用的 pingstudio 譯名（`overrides/*.json`，
  以英文名對照；pingstudio 查不到的條目保留上游譯名轉繁）
- 介面預設繁體中文（zh-Hant）；內容圖片直連英文站圖床
  （`https://5e.tools/img/`），本站不存放圖片
- 贊助區塊已移除；Service Worker 停用（避免訪客卡在舊版快取）
- 建置含零殘留驗證閘門（`validate.py`）：殘留簡體字未歸零即建置失敗

## 建置方式

本機：

```bash
git clone --depth 1 --branch cn2.0 https://github.com/tjliqy/5etools-cn.git upstream
pip install -r requirements.txt
python3 build_site.py --upstream upstream --out _site
```

部署：GitHub Actions（`.github/workflows/deploy.yml`）在 push 到 main
或手動觸發時，clone 上游、建置、部署到 GitHub Pages。
上游同步＝重新觸發 workflow；譯名覆寫表需重新產生時，
用 `tools/make_overrides.py` 對照 pingstudio 資料產生後 commit。

## 聲明與授權

> This site is unofficial Fan Content permitted under the Fan Content Policy.
> Not approved/endorsed by Wizards. Portions of the materials used are
> property of Wizards of the Coast. ©Wizards of the Coast LLC.

- 原文版權屬 Wizards of the Coast 所有。
- 中文譯文來源為 5etools 中文站（kiwee）漢化組與共庫成員及原譯者，
  依 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/)
  授權使用與分享（標示來源、非商業、相同方式分享）。
- 程式碼依 MIT 授權（上游）／本 repo 腳本同此。
- 內容警告：本站含有大量機器翻譯內容，使用時請自行鑑別，
  或僅使用已校對的部分（資料卡未顯示「⚠️機翻」者為已校對）。

## 下架聯絡

如有侵權疑慮或下架要求，請至
[GitHub Issues](https://github.com/Silent-16/5e-toolsCH/issues) 聯絡站長。
收到通知後將配合移除。

部署：GitHub Actions 建置後發布至 GitHub Pages（Source 需設為 GitHub Actions）。
