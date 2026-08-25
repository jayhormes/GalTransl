# GalTransl 泛用插件：file_inline_speaker（行首內嵌說話者）

## 適用判斷

遊戲腳本的說話者**內嵌在 message 行首**（`琴音「…」`）而非獨立 `name` 欄位時，
用這個插件。name 欄位本來就分離的（如 mozaiku）不需要。

## 前置需求（改過 GalTransl 本體）

`LLMTranslate.preprocess_trans_list` 的 analyse_dialogue 白名單必須包含
`"file_inline_speaker"`（本 repo 已加）。沒有它引號會留在 post_src，
Sakura 後端對有 speaker 的行再包一層 `name「…」` 變雙重引號，
解析剝引號時會把譯文引號吃掉 → 輸出遺失「」。

## 接入新遊戲 SOP（兩步，不改程式）

1. **掃語料定白/黑名單**：跑一次 label census，把以下填進專案 config.yaml 的
   `plugin: { file_inline_speaker: {...} }` 覆寫區：
   - 全假名角色名 → `allow_kana_names`
   - 被 `label_forbid_chars` 擋掉的真標籤（如懸念說話者 `？？`）→ 覆寫 `label_forbid_chars` 拿掉該字元後重掃，確認沒有新誤拆
   - 旁白誤拆 → `deny_labels`（精確比對，最優先）；成群的旁白前綴 → `narrative_prefixes`
2. **config.yaml 切插件**：`plugin: filePlugin: file_inline_speaker`
3. 若專案已有自動生成的空 `name替换表.csv`，**先刪掉**讓它以拆分後的 speaker 重新生成
   （檔案存在就不會重 dump）。

label census 範本：載入 plugin 後統計 name/names 分布 + 抽查 kana labels 是否全為角色。

## 已驗證（2026-08-25 kotoneiro 全量 round-trip，v1.1 + 專案覆寫）

- 35 檔 / 29,052 行，raw → load → analyse → recover → save 與 raw 完全一致（mismatch=0）；
  不經 analyse 的路徑也是 mismatch=0
- 16,810 單人 + 2 多人拆分；46 unique speakers
- 覆寫效果：allow_kana_names 找回 みずき×35、ゆま×3；label_forbid_chars 放行 ？？×22；
  deny_labels 擋掉 7 條旁白誤拆——增減正好對帳，無其他副作用
- 巢狀「「「、跨行不平衡引號、混用『…」全部可逆

## 核心機制備忘

- message 必須**保留 label 後完整原文含所有引號**——GalTransl analyse_dialogue 靠
  行首尾引號配對吃進 left/right_symbol，recover 原樣加回。預先去引號會導致配對失效。
- 不平衡／混用引號行一律照拆 speaker（跨行對話交給 analyse_dialogue 情況2/3 配對），
  旁白靠 label 過濾器（deny/forbid/kana/narrative/長度）擋，不靠引號平衡判斷。
- layout 以 basename 為 key（load 用 input 路徑、save 用 output 路徑，僅檔名相同）；
  子目錄有同名檔會互撞，load 時會 warning，請改檔名。
- save 只做「標籤接回行首」，不碰引號。

## 版本

- 1.1：新增 deny_labels；移除無作用的 mixed_quote_labels（原三個分支回傳相同，白名單從未生效）；
  per-file log 改為單檔計數並加鎖（load 由執行緒池並發）；label 排除集隨 quote_pairs 動態組成。
- 1.0：初版。
