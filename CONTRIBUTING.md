# 貢獻方式

## 回報問題
到 Issues 選範本。**不要寫姓名、身分證字號、公司名稱、真實薪資等個人資料。** 個案問題請打 1955（勞動權益）或勞保局 02-2396-1266，這裡不能處理。

## 改答案
1. 改 `data/answers/answers_a_b.py` 或 `answers_c_d_e.py`。`docs/ANSWERS.md` 和 `answers.json` 是自動產生的，不要直接改。
2. 每個金額、期限和條件都要有官方來源：全國法規資料庫、勞動部或勞保局。新聞和部落格不算。
3. 新舊制不同時，兩邊都寫，並標生效日。草案不能當現行規定。
4. 執行 `python tools/answers/build.py --links`，最後一行要是「沒過的項目：無」。

## 改配對
- 問題配錯題時，先開 issue 附上原句。
- `data/match/full/exam.jsonl` 是正式考題，已經鎖定。**不要拿來訓練或調整**，也不要把裡面的句子加進訓練檔。
- 重新訓練要用新的考題驗收，舊考題的分數不能算數。

## 改程式或畫面
1. 照 README 安裝並開啟。
2. 執行 `.app/venv/bin/python tools/check_app.py`（Windows 是 `.app\venv\Scripts\python.exe`），要「全部通過」。
3. 改到畫面時，再執行 `node tools/ui/screens.mjs http://127.0.0.1:8782 shots`，需要 Node.js 22 以上和 Chrome。畫面規範見 `docs/UI_DESIGN.md`。
4. 開 PR，寫清楚改了什麼、怎麼確認。

## 原則
- 小模型只選題號，不寫答案。
- 不連雲端模型，不記錄使用者的問題。
- 沒有把握就說沒有收錄。

送出 PR 表示你同意內容採本專案的 MIT 授權。
