# GalTransl 泛用插件：file_inline_speaker（行首內嵌說話者）

## 適用判斷

遊戲腳本的說話者**內嵌在 message 行首**（`琴音「…」`）而非獨立 `name` 欄位時，
用這個插件。name 欄位本來就分離的（如 mozaiku）不需要。

## 接入新遊戲 SOP（兩步，不改程式）

1. **掃語料定白名單**：跑一次 label census，把以下三類填進專案 config.yaml 的
   `plugin: { file_inline_speaker: {...} }` 覆寫區：
   - 混用引號『…」的群組/路人標籤 → `mixed_quote_labels`
   - 全假名角色名 → `allow_kana_names`
   - 旁白前綴詞（なお『…』等）→ `narrative_prefixes`
2. **config.yaml 切插件**：`plugin: filePlugin: file_inline_speaker`

label census 範本：載入 plugin 後統計 name/names 分布 + 抽查 kana labels 是否全為角色。

## 已驗證（2026-08-25 kotoneiro 全量 round-trip）

- 35 檔 / 29,052 行，raw → load → analyse → recover → save 後與 raw 完全一致（mismatch=0）
- 16,788 單人 + 2 多人拆分；45 unique speakers；tran.speaker 正確填充
- 巢狀「「「、跨行不平衡引號、混用『…」全部可逆

## 核心機制備忘

- message 必須**保留 label 後完整原文含所有引號**——GalTransl analyse_dialogue 靠
  行首尾引號配對吃進 left/right_symbol，recover 原樣加回。預先去引號會導致配對失效。
- layout 以 basename 為 key（load 用 input 路徑、save 用 output 路徑，僅檔名相同）
- save 只做「標籤接回行首」，不碰引號
