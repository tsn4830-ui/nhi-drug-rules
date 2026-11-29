# 健保藥品給付規定查詢

https://drug.drtsengshihting.com — 把健保署「藥品給付規定（整份帶走）」PDF 解析成可全文搜尋的單頁網站。純前端，無外部相依。

- 資料來源：衛生福利部中央健康保險署 https://www.nhi.gov.tw/ch/np-2508-1.html
- 僅供查詢參考；申報與給付以健保署公告為準。

## 結構

| 路徑 | 用途 |
|---|---|
| `public/index.html` | 單頁應用，讀 `data.json`、`version.json` |
| `public/data.json` | 條目陣列 `{c,t,s,p,x}` |
| `public/version.json` | 版本、PDF 連結與 sha256、檢查時間、狀態 |
| `tools/parse.py` | `pdftotext -layout` 輸出 → data.json |
| `tools/update.py` | 每日檢查與重建（下方） |
| `wrangler.jsonc` | Cloudflare Worker（靜態資產）＋自訂網域 |

## 自動更新

`tools/update.py` 由 launchd（`~/Library/LaunchAgents/com.atingdoctor.nhi-drug-rules.plist`）每天 21:10 執行：

1. 嘗試讀版本頁找新 PDF 連結（通常被 Cloudflare challenge 擋，屬預期，不繞過）；讀不到就用 `version.json` 的 `pdf_url`
2. 下載 PDF，**以 sha256 比對**（健保署會在同一版號下靜默修正內容）
3. 有變動 → `pdftotext -layout` → `parse.py` → 驗證（>600 條、章節 0/1–15/A 齊全、有 5.1.3、條目數不掉超過 10%）
4. 寫回 `public/`，`git commit && git push`，`npx wrangler deploy`
5. 通知：macOS 通知；若 `~/.config/nhi-drug-rules.env` 有 `NTFY_URL=` 也推 ntfy

手動：`python3 -I tools/update.py [--force] [--no-deploy]`，log 在 `work/update.log`。

**新版偵測**：版本頁讀不到時，靠 claude.ai 舊排程（用 Chrome 讀版本頁）把新版存成 `~/Library/CloudStorage/Dropbox/Mac/Downloads/nhi_drug_rules_<版本>.pdf`；`update.py` 每晚掃這裡，版號大於本站就用它重建。之後若舊連結仍回舊版，腳本不會倒退，而是標 error 並通知「請把新 PDF 連結填進 `public/version.json` 的 `pdf_url`」。
