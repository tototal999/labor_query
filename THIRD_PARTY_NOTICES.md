# 第三方聲明

本專案的 MIT 授權只涵蓋自己寫的部分。下面這些依各自的授權。

| 項目 | 用在哪裡 | 授權 |
|---|---|---|
| [Qwen3.5-0.8B](https://huggingface.co/Qwen/Qwen3.5-0.8B) | 原始模型。不放在這個專案裡，第一次執行時從 Hugging Face 下載；`models/match50/` 的 LoRA 是在它上面訓練的 | Apache-2.0 |
| [supra126/taiwan-payroll](https://github.com/supra126/taiwan-payroll) | `src/retire_calc.py` 參考老年給付公式的寫法 | MIT，全文在 `licenses/taiwan-payroll-LICENSE.txt` |
| 全國法規資料庫、行政院公報的法規條文 | `data/law_source/`、`data/raw_md/`、`db/labor_law.db` | 法律和命令依著作權法第 9 條不受著作權保護 |
| 勞動部勞工保險局網站 | 金額、辦法說明，以及 `outputs/evidence/p7_4/` 的試算畫面截圖 | [政府資料開放授權條款第 1 版](https://www.bli.gov.tw/0016052.html)，資料來源：勞動部勞工保險局。機關標誌不在授權範圍 |
| 勞動部網站 | 答案引用的說明 | [政府資料開放授權條款第 1 版](https://www.mol.gov.tw/2578/2584/3276/)，資料來源：勞動部 |
| PyTorch、Transformers、PEFT 等套件 | 執行時下載，不放在這個專案裡 | 依各套件的授權 |

本專案和勞動部、勞工保險局、Qwen 團隊沒有任何隸屬或合作關係，他們也沒有認可本專案。

## AI 協助的部分
- 程式、答案整理和訓練句由 Claude 協助撰寫；考題、練習題和部分審稿由 Gemini 協助。
- 使用時回答問題的只有本機的 0.8B，不連雲端模型。
