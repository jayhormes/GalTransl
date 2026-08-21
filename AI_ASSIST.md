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
   - `AI修`：產生校對提案。
   - `AI前`：產生下次重翻使用的來源預處理提案。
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

## 安全與失敗行為

- App Server 使用隔離的暫存工作目錄、read-only sandbox、`approvalPolicy: never`，並關閉 turn 的網路權限。
- 只接受符合 JSON Schema 的最終訊息。
- 控制符或換行驗證失敗的提案會改標為人工確認，不能直接勾選套用。
- AI Assist 失敗不會改變主翻譯後端設定，也不會使已完成的 MiniMax/Sakura 翻譯失效。
