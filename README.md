# 勞保小助手

**English summary.** A local, offline question-matching helper for Taiwan labor insurance and labor rights. A fine-tuned 0.8B model (LoRA on Qwen3.5-0.8B) maps a colloquial Chinese question to one of 50 pre-written, source-cited answers, or says the topic is not covered. The model never writes answers. Runs on Windows and Apple Silicon Macs, CPU only. For reference only, not legal advice.

打一句平常講的話，找出最接近的標準答案。共 50 題台灣勞保和勞動權益的常見問題，**答案事先寫好，每題附官方來源和資料日期**。

![電腦畫面](docs/images/answer.png)

## 解決什麼問題

勞保和勞動法規很難查：條文用詞和平常講話不同，網路文章常常過期，而一般 AI 聊天會把金額和條件講錯。這個專案把兩件事分開：

- **答案事先定好**：每題查過官方來源、標資料日期，2027 年新舊制都寫清楚。
- **小模型只負責聽懂問題**：自己訓練的 0.8B 只選題號，不寫答案。沒收錄的問題會直接說沒有，並告訴你該問哪個機關。

另外可以試算勞保費和退休金。全部在你自己的電腦上執行，問題和試算填的內容不會傳出去，也不會存檔。

> **僅供參考，以勞保局核定和主管機關的說明為準，不是法律意見。**

## 目前狀態

試用版。50 題答案、小模型、網頁和安裝檔都完成，正在公開試用，歡迎[回報試用結果](https://github.com/tototal999/labor_query/issues/new?template=trial.yml)，答對、答錯都有幫助。版本變更見 [CHANGELOG.md](CHANGELOG.md)，計畫和證據見 [PLAN_ANSWERS.md](PLAN_ANSWERS.md)。

答案的資料日期是 2026-12-26。跨到新年度，或超過半年沒有重新核對，畫面會自動提醒可能過期。

## 安裝和使用

需要 Windows 10／11（64 位元），或 M 系列晶片的 Mac；記憶體建議 16 GB（8 GB 可以用，但查詢偶爾要等幾秒），硬碟空出 6 GB，不用顯示卡。

1. 到 [Releases](https://github.com/tototal999/labor_query/releases) 下載最新版的 `labor_helper.zip`，解壓縮到 C 槽或 D 槽，不要放在 OneDrive 同步的資料夾。
2. 開啟：
   - **Windows**：點兩下 `start.bat`。如果出現「Windows 已保護您的電腦」，按「其他資訊 → 仍要執行」。
   - **Mac**：打開「終端機」，輸入 `bash `（後面有一個空格），把 `start.command` 拖進視窗，按 Enter。
3. 第一次會下載工具（約 0.5 GB）和模型（約 1.7 GB），之後不用再下載，不連網也能用。
4. 看到「勞保小助手已經開好」，瀏覽器會自動打開。沒有打開的話，自己開 http://127.0.0.1:8782 。
5. 用完把黑色視窗（Mac 是終端機視窗）關掉。

### 更新到新版

先關掉勞保小助手，再下載新的 `labor_helper.zip`。模型不用重新下載。

- **Windows**：解壓縮到原本的位置，問到同名檔案時選「取代目的地中的檔案」。
- **Mac**：先在「下載」資料夾解壓縮。打開「終端機」，輸入 `ditto` 和一個空格，把新的 `labor_helper` 資料夾拖進視窗，再把舊的 `labor_helper` 資料夾拖進視窗，按 Enter。**不要在 Finder 用拖曳選「取代」**，會連模型一起刪掉。

不想用了，把整個資料夾刪掉就好，下載的東西都在裡面。

## 準不準、快不快

| 項目 | 結果 |
|---|---|
| 正式考試 100 題（訓練前鎖定，只考一次） | 對 96 題，配錯 1 題，3 題有收錄卻說沒有 |
| 同一份考題的比較基準 | 同義詞清單 53 題、現成語意模型 45 題、沒訓練的 0.8B 26 題 |
| Windows 11 筆電（Ryzen 5 7535HS，只用 CPU） | 查 100 次，一般 0.41 秒，最慢 0.52 秒 |
| Mac mini M4 | 最慢 0.17 秒 |

細節見 [考試結果](outputs/evidence/s3_full_result.md) 和 [測速紀錄](outputs/evidence/s3_speed.md)。考題由另一個 AI 出題，不是真實使用者的問題，實際使用的準確率可能不同。

## 已知限制

- 只有 50 題。沒收錄的問題不會回答。
- 常見錯字會先改正，其他錯字還是可能認不出來。換個說法再問，或到「全部題目」搜尋。
- 一次只看一句，不記得上一句。
- 記憶體只有 8 GB 的電腦，查詢偶爾要等幾秒。
- 答案由 AI 協助整理，查過官方來源和條號，**沒有經過律師或勞保局審定**。

## 怎麼運作

你的問題 → 0.8B 小模型替 50 題和「沒收錄」各打一個分數 → 分數夠清楚才給題號 → 顯示事先寫好的答案。

| 位置 | 內容 |
|---|---|
| `data/answers/`、`docs/ANSWERS.md` | 50 題答案；後者方便閱讀 |
| `src/answers_app.py`、`src/matcher.py`、`src/answers_web/` | 網頁和配對 |
| `src/retire_calc.py` | 試算 |
| `models/match50/` | 訓練好的 LoRA。原始模型 Qwen3.5-0.8B 會自動從 Hugging Face 下載 |
| `data/match/full/`、`tools/match/` | 訓練句、考題、訓練程式 |
| `tools/check_app.py`、`tools/ui/screens.mjs` | 功能檢查和畫面檢查 |
| `docs/OLD_EXPERIMENT.md`、`PLAN.md` | 更早的做法，已停止，保留作紀錄 |

## 一起改進

最需要的是四種回報：**試用結果、答案錯了或過期、問題配錯題、安裝卡住**。請到 [Issues](https://github.com/tototal999/labor_query/issues) 選對應的範本，不要寫個人資料。想改內容或程式，先看 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 授權

程式、答案和 LoRA 採 [MIT 授權](LICENSE)。用到的模型、程式和官方資料見 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
