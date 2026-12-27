# PLAN_ANSWERS.md：勞保標準答案庫

**一句話：常見問題的答案事先寫好並查證，自己訓練的 0.8B 模型只負責聽懂問題、選出題號，不寫答案。**

- 狀態：大綱 Jim 已同意（2026-12-26 17:43「同意，給 agy review」）。S1 完成；S2 完成；S3 的 10 題小試第 1 輪沒通過，Jim 2026-12-27 05:04 決定重練，第 2 輪 09:01 通過（79/80，`outputs/evidence/s3_pilot2_result.md`）；50 題正式訓練 10:12 通過（96/100，硬答 1，`outputs/evidence/s3_full_result.md`）；S4 完成（2026-12-27，雲端 Mac 查詢偏慢，見 `outputs/evidence/s4_result.md`）；S4.1 右下角小幫手完成，v0.2 已放上 GitHub（2026-12-27）；下一步 S5 試用。家用 Windows 測速 2026-12-27 16:46 通過，最慢 0.52 秒，S3 全部完成。
- 模型（Jim 2026-12-26 18:00、18:02 決定）：成品必須有模型，而且要自己訓練。訓練 Qwen3.5-0.8B，輸入口語問題，只輸出題號（A01～E11）或「沒收錄」。它不背法規、不寫答案，和 memo 不同。訓練出來的 LoRA 可以放上 repo，原始模型由使用者從官方來源下載。
- 分享方式（Jim 2026-12-26 17:49、17:50 決定）：在 GitHub 分享原始碼，就用現在的 repo `tototal999/labor_query`，對方下載到自己的電腦安裝使用。不做手機版。
- 舊計畫 `PLAN.md`（0.8B 記憶模型＋2B）已停止，保留作紀錄。本計畫不使用 memo，也不再訓練它。
- 標「（agy）」的是審稿後補上的驗證細節，不改步驟、順序和門檻。
- 沒有 Jim 明確同意，不改本檔的項目、順序和門檻。
- 做完才打勾，並附證據。沒驗證的不寫完成。

## 為什麼這樣做

舊實驗把完全正確的規定直接交給 2B，40 題最多也只答對 22 題（`outputs/evidence/p10_4_result.md`）。問題出在讓小模型寫答案，所以新做法不讓模型寫。

這個做法要成立，三件事都要對：答案寫得對（S2）、問題配得對（S3）、沒收錄時會明說（S3、S4）。

## 固定規則

1. 要分享給大家用：對方從 GitHub 下載，在自己的電腦上開網頁使用。配對在使用者的電腦上完成，問題內容不傳出去。第一次安裝要連網下載原始模型（Qwen3.5-0.8B，約 1.75GB），README 要寫清楚。
2. 不用雲端模型回答使用者的問題，不用 4B 模型，不用公司資料。agy（Gemini）只在開發時審稿。
3. 沒收錄的問題要明說沒有，並列出相關規定或官方管道，不硬答。
4. 金額用現有的試算（`src/retire_calc.py`），不由模型計算。
5. 2027-01-01 生效的新制要標生效日，新舊制都寫清楚。草案不能當成現行規定。
6. 現有的條文資料庫、試算和 391 條規定可以沿用，但寫答案時每一條都要重新核對官方來源。
7. 舊檔案、模型、網頁都不刪。
8. 每完成一個階段推送到 repo 的 main，不強制推送。推送前檢查沒有金鑰和模型權重；唯一例外是配對用的 LoRA（Jim 2026-12-26 18:02 同意）。Jim 最後確認前，repo 維持 private。

## 步驟與完成標準

### S1 定題目
- [x] 50 題清單，涵蓋離職和失業、生病和受傷、生小孩和育嬰、退休、日常五類。證據：`docs/S1_QUESTIONS.md`
- [x] agy 審過計畫和清單，共兩輪。證據：`docs/REVIEW_S1_agy_20261226.md`
- [x] Jim 同意清單。證據：Jim 2026-12-26 18:02「同意」

### S2 寫答案（S1 經 Jim 同意後才開始）
每題固定五項：一句話結論；條件和例外；準備什麼、去哪辦；條號和官網連結；資料日期。
- [x] 50 題都有五項內容，每題都有官方來源。證據：`docs/ANSWERS.md`、`outputs/evidence/s2_checks.md`
- [x] （agy）官網連結都打得開，題目之間沒有互相矛盾，金額例子和試算一致。證據：`outputs/evidence/s2_checks.md`、`outputs/evidence/s2_consistency.md`（2026-12-27 重跑）
- [x] agy 逐題審過。證據：`docs/REVIEW_S2_agy_20261226.md`（兩輪，2026-12-26 22:04 完成）
- [x] Jim 看過，覺得看得懂。證據：問「50 題答案看過、同意了嗎？」，Jim 2026-12-27 09:06 回「同意」

### S3 訓練和測配對
做法見 `docs/S3_DESIGN.md`。
0.8B 是成品必用的模型。同義詞清單、現成語意模型、沒訓練的 0.8B 只當比較基準，用同一份考題，看得出訓練有沒有用。
- [x] 正式訓練前，先用原始 0.8B 在 Windows 和沒有獨立顯示卡的電腦試跑，2 秒內能回答。不行就先回報 Jim。Jim 2026-12-27 09:24 決定延後、不擋訓練，所以改在訓練後用訓練好的 0.8B 量。2026-12-27 16:46 在 Jim 的 Windows 11 筆電只用 CPU 查 100 次，最慢 0.52 秒，通過；沒有獨立顯示卡的雲端 Windows 最慢 1.41 秒。證據：`outputs/evidence/s3_speed.md`
- [x] 先用 10 題小量訓練 0.8B（Jim 2026-12-26 18:36 決定），比較訓練前後，回報 Jim 後再練 50 題。小試用另外出的考題，不動用正式考題；標準在訓練前寫好。2026-12-26 20:03 小考沒通過：對 73 題，但硬答 3 題，超過 2 題。Jim 2026-12-27 決定重練，換新小考，09:01 通過：對 79 題，硬答 1 題。證據：`docs/S3_PILOT.md`、`outputs/evidence/s3_pilot_result.md`、`outputs/evidence/s3_pilot2_result.md`
- [x] 正式考題 100 題，75 題有收錄、25 題沒收錄，在訓練前鎖定，只跑一次。不由出訓練問法的人出。證據：`data/match/full/lock.json`（2026-12-27 09:37 鎖定，agy 出題），10:12 考一次
- [x] 訓練檔和練習題都不和正式考題重複或近似。證據：`data/match/full/lock.json`、`outputs/evidence/s3_full_result.md`
- [x] 訓練檔先由沒參與寫教材的另一個 Claude 全部審過，agy 抽查一小部分（Jim 2026-12-27 07:42 改，原本是 agy 全審）。證據：`docs/S3_DESIGN.md` 最後兩節、`tools/match/review_fixes50.json`
- [x] （agy）模型設定和拒答門檻只用練習題調，定案提交後才跑正式考題。證據：`data/match/full/dev.jsonl`、`thresholds.json`，提交 f868637（考試前）
- [x] 0.8B 訓練後對 90 題以上，硬答最多 3 題。沒過就停。2026-12-27 10:12 對 96 題、硬答 1 題，通過。證據：`outputs/evidence/s3_full_result.md`
  - 對：有收錄的配到對的題目，沒收錄的說沒有。
  - 硬答：配到別題，或沒收錄卻給答案。
  - 有收錄卻說沒有，算不正確，但不算硬答。四種結果分開報。
- [x] 三種比較基準都考同一份題目。證據：`outputs/evidence/s3_full_result.md`
- [x] 訓練後的模型查一次最多 2 秒。證據：最慢 0.17 秒，Mac M4、16 GB、只用 CPU，`outputs/evidence/s3_full_result.md`。家用 Windows 筆電最慢 0.52 秒，`outputs/evidence/s3_speed.md`

### S4 做網頁
畫面全部依 Jim 提供的 Ant Design v6 規範做，不偏離（Jim 2026-12-27 09:23「依規範」）：主色 #1677FF、內文 14px、按鈕和輸入框高 32px，手機也一樣。逐項對照見 `docs/UI_DESIGN.md`，正式版照現在的 `src/answers_web/index.html` 做。不加 React 或 antd 套件，安裝才簡單。
- [x] 畫面草稿給 Jim 看過：提問、答案、沒收錄、試算。配對還沒訓練好，草稿由人選題代替。證據：`src/answers_web/index.html`；Jim 2026-12-27 09:18 要求照規範重新設計，重做後 09:23 回「依規範」
- [x] 下載後在自己的電腦開網頁使用，Mac 和 Windows 都能照 README 裝好、執行。證據：`outputs/evidence/s4_result.md`、`outputs/evidence/s4_install/`；（agy）要在沒裝過本專案的乾淨環境測
- [x] 配不到時明說沒有收錄，並附官方管道。證據：`outputs/evidence/s4_install/*/pc_none.png`
- [x] 併入現有試算。證據：13 組和 `src/retire_calc.py` 一致，`outputs/evidence/s4_result.md`；（agy）負數、非數字等錯誤輸入會被擋下
- [x] 每題標「僅供參考，以勞保局核定為準」。證據：50 題逐題檢查，`outputs/evidence/s4_result.md`
- [x] （agy）答案超過半年沒核對，或跨到新年度時，畫面自動提醒可能過期。證據：`outputs/evidence/s4_install/*/stale_2027-01-01.png`、`outputs/evidence/s4_result.md`

### S4.1 右下角小幫手（v0.2）
Jim 2026-12-27 16:18 提出，16:25 選 1 號三花貓並同意加進計畫、出 v0.2。每頁右下角有三花貓按鈕，打開是淡黃色對話框。用同一個 0.8B 和同樣 50 題答案，不重新訓練，不會自己寫答案。對話只留在網頁裡，重新整理就清掉。
- [x] 做進網頁：有收錄回重點並能跳到完整答案，沒收錄明說並附電話，過期會提醒。證據：`outputs/evidence/s4_1_install/`
- [x] 正式考題 100 題，小幫手和「問問題」頁選到同一題。只確認接線，不是重新考試。證據：Mac M4、雲端 Windows、雲端 Mac 都是 100／100，`outputs/evidence/s4_1_install/*/screens.log`
- [x] 全新的 Windows 和 Mac 雲端電腦試裝通過。證據：GitHub Actions 執行編號 52081567321，查詢最慢 1.41 秒和 1.55 秒，`outputs/evidence/s4_1_install/`
- [x] 在 GitHub 出 v0.2，repo 維持私人。證據：Releases 的 v0.2

### S5 試用
- [ ] 5 位家人朋友實際問過，答不到和配錯的問題都記下來。證據：試用紀錄（不記個人資料）
- [ ] 試用者至少一位是照 README 自己安裝的。證據：安裝時卡住的地方

### S6 公開
Jim 2026-12-27 16:51 決定：先公開，以後再申請 Codex for Open Source；公開前先把文件整理好。README、LICENSE（MIT，待確認）、第三方聲明、貢獻方式、版本紀錄、回報範本已備好，檢查結果在 `outputs/evidence/s6_publish_check.md`，等 Jim 決定。
- [ ] 列出 repo 和提交歷史裡不適合公開的內容：個人資料、本機路徑、email、金鑰、舊測試紀錄。由 Jim 決定留或移除。證據：清單和 Jim 的決定
- [ ] 選好授權條款。證據：LICENSE 檔
- [ ] Jim 最後確認才公開。證據：Jim 的回覆
