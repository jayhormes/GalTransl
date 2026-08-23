# GalTransl AI Assist

AI Assist 是獨立於主翻譯後端的輔助層。MiniMax、Sakura 或其他既有後端仍負責主翻譯；AI Assist 只對選取的問題句進行校對，或產生經使用者核准後才會套用的譯前來源 override。

目前內建兩個 provider：

- `app-server`：透過可設定的外部指令，以 JSONL/stdio App Server 協定呼叫。預設是 `codex app-server`，也能換成其他相容 executable。
- `openai-compatible`：透過 OpenAI-compatible Chat Completions HTTP 端點呼叫，可設定 endpoint、API key 與任意模型名稱。

## 使用 Codex／ChatGPT 訂閱

1. 安裝並登入 Codex CLI；AI Assist 不會把 ChatGPT token 寫進專案 YAML。
2. 在專案「配置編輯 → AI Assist」啟用功能。
3. 保留 `provider: app-server`，設定希望使用的模型與 reasoning effort。
4. 儲存設定後按「檢查已儲存設定的連線」。
5. 到「快取與問題 → 問題」，在問題類型旁使用：
   - `AI 校對`：產生校對提案。
   - `AI 譯前`：產生下次重翻使用的來源預處理提案。
6. 檢查逐句 diff，勾選後再套用。

官方 OpenAI 文件：

- [Codex App Server](https://learn.chatgpt.com/docs/app-server)
- [GPT-5.6 Luna](https://developers.openai.com/api/docs/models/gpt-5.6-luna)

App Server 仍屬實驗性整合面；升級 Codex CLI 後若協定有變，可用 `codex app-server generate-json-schema --experimental --out <dir>` 產生該版本 schema 進行比對。

## 設定範例

```yaml
aiAssist:
  enabled: true
  provider: app-server
  model: gpt-5.6-luna
  reasoningEffort: max
  timeoutSeconds: 600

  providerOptions:
    app-server:
      command: codex
      args: [app-server]
      transport: stdio
      validateModel: true

    openai-compatible:
      endpoint: https://api.openai.com/v1
      apiKey: ""
      responseFormat: true
      sendReasoningEffort: true

  repair:
    batchSize: 12
    contextLines: 2
    maxItems: 50

  preprocess:
    batchSize: 12
    contextLines: 2
    maxItems: 50
    autoEnablePlugin: true

  analysis:
    maxLines: 800
    maxChars: 80000
    maxItems: 100
    evidencePerItem: 3
    allowRestricted: false
    restrictedPatterns: []
```

### 更換 executable 或模型

AI Assist 核心不依賴 `codex` 這個檔名。只要新的工具實作相同 App Server 方法，就能修改：

```yaml
aiAssist:
  provider: app-server
  model: gpt-5.6-sol
  reasoningEffort: xhigh
  providerOptions:
    app-server:
      command: new-ai-tool
      args: [serve, --stdio]
```

`app-server` provider 會用 `model/list` 驗證模型與 reasoning effort。若替代工具未實作模型目錄，可將 `validateModel` 設為 `false`；thread/turn 與結構化輸出方法仍必須相容。

若工具使用不同協定，新增一個繼承 `AIAssistProvider` 的 adapter，並在 provider registry 註冊即可。UI、審查流程及 cache 套用邏輯不需要修改。

## 問題修正資料流

AI Assist 讀取選取 cache 項目的來源、說話人、目前譯文、問題標籤及前後文。模型只回傳結構化提案，不直接編輯檔案。

套用時 GalTransl 會：

1. 確認 cache 內容與審查時的 hash 相同。
2. 保護 `TM-approved` 項目。
3. 驗證控制符與換行。
4. 保留 MiniMax/Sakura 的 `pre_dst`。
5. 將 AI 提案寫入 `proofread_dst`，並記錄 `proofread_by`。
6. 重跑字典、最終 preview 與問題分析。

若 cache 在 AI 審查後已被修改，該項目會略過，不會覆寫新內容。

## 譯前 override

譯前提案不會立即改動輸入檔。核准後會寫入：

```text
transl_cache/.ai_assist/preprocess_overrides.json
```

並可自動啟用：

```yaml
plugin:
  textPlugins:
    - text_ai_assist_preprocess
```

這個 plugin 不呼叫網路，只按照 `pre_src + speaker` fingerprint 套用已核准的 `post_src_override`。因此同一提案在重跑時是穩定的，不會因 AI 每次產生不同文字而持續造成 cache miss。

套用譯前 override 後，需要讓對應句子重新翻譯；可刪除該句 cache，或將適合的問題關鍵字加入 `retranslKey`。

## 專案預分析（步驟 0）

桌面版專案選單的「AI Assist → 專案預分析」會直接透過專案目前設定的 file plugin 解析 `gt_input`，因此不限定 GalTransl 標準 JSON。它會建立四種一次性草稿：

- `address`：說話者 → 被稱呼者 → 允許稱呼形。
- `pov`：檔案 → 主要視角／性別／備註。
- `route`：路線 → 檔案歸屬／劇情摘要。
- `dictionary`：來源詞／目標詞／`gpt|pre|post` 分類／備註。

產生草稿會在後端背景執行。介面會持續顯示目前階段、完成比例、運作時間、處理速度、預估剩餘時間及最近 200 筆 Log；離開再回到頁面仍可取回同一個工作的即時狀態。按「停止」會取消正在等待的 AI 請求並安全結束，未完成的草稿不會覆寫既有草稿。

每個候選必須附上可回查到 `filename + index` 的原文證據。AI 回傳的證據文字不受信任，後端會重新以目前 corpus 的原文覆蓋；沒有有效證據的候選會標為人工確認。

草稿保存在：

```text
transl_cache/.ai_assist/drafts/
  address.json
  pov.json
  route.json
  dictionary.json
```

草稿不會直接改動正式資料。使用者可在 UI 修改候選的 JSON value，勾選後才發布：

| 草稿 | 發布目的地 |
| --- | --- |
| 稱呼表 | `稱呼表.csv`，並設定 `text_speaker_address_check` |
| 視角表 | `视角表.csv` |
| 路線圖 | `路线图.json` |
| 字典池 | 專案設定中的譯前／GPT／譯後字典；不存在時建立 AI Assist 專案字典 |

發布前會重新計算完整輸入 corpus hash。如果 `gt_input` 在產生草稿後改變，發布會被拒絕，必須重新分析，避免寫入過期結論。

### R 級政策 B

專案預分析在送出模型前會先以本地 regex 過濾明確 R 級行。預設 `allowRestricted: false`，命中的行不會送給 AI provider。

若要放行，必須同時：

1. 在 AI Assist 設定將 `analysis.allowRestricted` 設為 `true`。
2. 在每次產生草稿時勾選「本次明確放行 R 級內容」。

`restrictedPatterns` 可加入專案自己的 regex，每行一條。這是保守的本地預掃描，不取代你的完整 `rate_lines.py` 分級；若已有更完整的分級器，仍應在 AI 預分析前先執行。

## 安全與失敗行為

- App Server 使用隔離的暫存工作目錄、read-only sandbox、`approvalPolicy: never`，並關閉 turn 的網路權限。
- 只接受符合 JSON Schema 的最終訊息。
- 控制符或換行驗證失敗的提案會改標為人工確認，不能直接勾選套用。
- AI Assist 失敗不會改變主翻譯後端設定，也不會使已完成的 MiniMax/Sakura 翻譯失效。
- 專案預分析採跨檔案均衡抽樣，`maxLines`／`maxChars` 是成本上限，不代表完整 corpus 的每一行都會送給模型。

## 文本掃描（分級＋語彙候補／實體詞）

文本掃描用設定好的 AI Assist provider 對整個 `gt_input` corpus 做逐窗掃描，共兩種模式（共用分窗、進度、增量持久化與逐檔重掃合併的跑道）：

**分級＋語彙**（`rating_vocab`，預設）：

- **分級**：每窗判定是否含 R18 內容（任何一行涉及即整窗 R）。內建 R18 詞表命中會直接強制 R；模型判定與詞表取聯集。後端呼叫失敗時依 `scan.failClosed`（預設 true）保守標 R。
- **語彙候補**：窗內出現的擬聲詞、俗語、暱稱、口癖詞。（實測註記：嚴格契約措辭在此模式會壓低召回，已驗證否決；嚴格契約只用於實體詞模式。）

**專名／實體詞**（`entity_terms`）：抽取人名／地名／組織（含家族種族）／特殊物品四類專有名詞，說話者名以 metadata 注入視窗（不改寫 corpus）。供空專案第 0 段建立稱呼表與字典池候補。

兩種模式的候選都經過：幻覺防線（詞必須真實出現於原文）、**結構片段防污染**（候選含控制碼／標記／轉義片段一律拒收——它們真實存在於原文、幻覺防線擋不住；內建 `*XX`／`\n`／標籤／占位符模式，`scan.protectedPatterns` 可追加專案格式）、**全文精確回查**（回到 corpus 重算實際出現數與例句位置，逐行長詞 span 優先——子詞被父詞覆蓋的出現不重複計數、獨立出現仍保留；純殘缺前綴不進清單）、**canonical 聚合**（只正規化全形英數字，surface forms 分開保存）、已入典標記。

操作位置在「AI Assist → 文本掃描」區塊：模式切換、掃描全部或指定 `gt_input` 來源檔、即時進度、R 行統計、候補清單（型別徽章、點擊跳轉例句、一鍵複製未入典詞）。逐句分級仍以 R/G 徽章顯示在快取條目上。

掃描期間會顯示視窗完成數、運作時間、每分鐘處理視窗數、預估剩餘時間與逐檔 Log。按「停止」會取消目前的 AI 視窗請求；已完成視窗會先增量保存，未開始的視窗不處理，因此中止後仍可檢視已安全寫入的部分結果。

結果存於 `transl_cache/.ai_assist/scan/` 下的 `ratings.json`（`{檔名: {行號: "R"|"G"}}`）、`terms.json` 與 `entities.json`，重掃某檔只重置該檔、其他檔結果保留。分級表可供下游軟閘門（如二審工具）決定哪些行不上雲。

掃描走的是與 AI 校對／AI 譯前相同的 provider 設定；要用本地模型（如 llama.cpp 上的小模型）做分級，把 `openai-compatible` 的 endpoint 指到本地服務再啟動掃描即可。`response_format`（JSON Schema）與純文字 JSON 解析（含 `<think>` 剝除）皆支援。

## AI Assist 後端切換（翻譯後端 profile 整合）

AI Assist 的後端統一在「翻譯後端設定」頁維護：每個 profile 可勾選 OpenAI 相容介面、Sakura 本地模型，或 App Server（Codex 等 JSONL/stdio 工具，僅 AI Assist 使用、翻譯任務忽略）。專案設定的 AI Assist 區塊與 AI Assist 頁頂的「AI Assist 後端」下拉（兩處同步）直接選用 profile（如 codex／minimax／14B），預分析、文本掃描與 AI 校對／AI 譯前即以該端點執行；選「依專案 YAML 設定」則沿用 aiAssist 區塊原設定（進階，YAML 檢視編輯）。

- 選擇按專案記憶（桌面端本地保存），請求時把 profile 內容一併帶給後端套用，不寫入專案 YAML；profile 另會同步存到伺服器端全域檔，供以名稱解析
- AppServer profile 優先（command／args／model／reasoningEffort 直接覆蓋 aiAssist）；其次 OpenAI-Compatible 取第一個 token 的 endpoint／token／modelName；最後 SakuraLLM 取第一個 endpoint；`/v1` 與 `/chat/completions` 結尾自動正規化
- 經 HTTP profile 覆蓋時 `responseFormat` 走 JSON Schema 優先（端點不支援時自動退回純文字 JSON 解析，含 `<think>` 剝除）、`sendReasoningEffort` 以相容性優先關閉；aiAssist.enabled 仍須開啟
- 推理模型（MiniMax 等）think 吃光 completion 額度時，provider 會自動加大 `maxTokens`（預設 16384，升級至 32768／65536）重試；專案 YAML 自訂的 `providerOptions.openai-compatible.maxTokens` 不會被 profile 覆蓋
- 只有 AppServer 的 profile 不會出現在翻譯後端的下拉選單裡（翻譯不支援該協定）
