# 在 GalTransl 使用 MiniMax Token Plan

> 最後確認日期：2026-08-21。MiniMax 的模型名稱、套餐及限制可能調整，使用前可再次查看本文末尾的官方文件。

MiniMax Token Plan 提供 OpenAI-compatible 與 Anthropic-compatible 介面。GalTransl 目前已經使用 OpenAI Python SDK 呼叫 Chat Completions，因此應直接使用現有的 `OpenAI-Compatible` 後端，不需要新增 adapter，也不需要修改 `SakuraLLM`。

## 1. 取得 Subscription Key

1. 登入購買 Token Plan 時使用的 MiniMax 平台。
2. 前往 Token Plan／Subscription Key 頁面。
3. 取得以 `sk-cp-...` 開頭的 Subscription Key。

Subscription Key 與一般按量付費 API Key 是兩種不同的 Key，不能互換。請勿將真正的 Key 提交到 Git repository、issue 或日誌中。

## 2. 選擇正確的 API 區域

Key 和 API endpoint 必須來自相同區域：

| 帳號平台 | GalTransl Base URL |
| --- | --- |
| 全球站 `platform.minimax.io` | `https://api.minimax.io/v1` |
| 中國站 `platform.minimaxi.com` | `https://api.minimaxi.com/v1` |

區域選錯時，常見結果是 API Key 無效或未授權。

## 3. 桌面端設定

建議建立一個新的後端 profile，例如 `MiniMax Token Plan`，不要直接改寫原有的 Sakura profile。

在後端設定中啟用 `OpenAI-Compatible`，填入：

| 欄位 | 建議值 |
| --- | --- |
| API Key | `sk-cp-你的-Subscription-Key` |
| Base URL（全球站） | `https://api.minimax.io/v1` |
| Base URL（中國站） | `https://api.minimaxi.com/v1` |
| 模型名稱 | `MiniMax-M3` |
| 串流 | 關閉 |
| API timeout | `300` |

目前官方文件建議的 Token Plan 模型為 `MiniMax-M3`。如果模型選單沒有顯示它，可先使用 GalTransl 的模型查詢功能，或依下一節的方法查詢 `/v1/models`。

## 4. YAML 設定範例

全球站：

```yaml
backendSpecific:
  OpenAI-Compatible:
    tokens:
      - token: sk-cp-你的-Subscription-Key
        endpoint: https://api.minimax.io/v1
        modelName: MiniMax-M3
        stream: false

    tokenStrategy: fallback
    checkAvailable: true
    checkAvailableConcurrency: 1
    globalRequestRPM: 0
    stream: false
    apiTimeout: 300
    apiErrorWait: auto
```

中國站只需更換 endpoint：

```yaml
endpoint: https://api.minimaxi.com/v1
```

只有一組 Key 時，`tokenStrategy: fallback` 和 `random` 沒有實質差異；使用 `fallback` 比較容易在日後加入其他備援 Key。

## 5. 建議的初始並行設定

Token Plan 可能依 RPM、TPM、尖峰流量，以及 5 小時／每週額度窗口限制請求。GalTransl 預設的高並行設定可能太激進，第一次使用建議：

```yaml
common:
  workersPerProject: 2
  autoAdjustWorkers: true
```

確認沒有頻繁出現 HTTP 429 後，再逐步提高 `workersPerProject`。Token Plan 的剩餘額度以 MiniMax 控制台 usage bar 為準。

## 6. 為什麼建議先關閉串流

MiniMax-M3 預設使用 adaptive thinking。如果請求沒有啟用 `reasoning_split`，思考內容可能以 `<think>...</think>` 混在一般文字輸出中。

GalTransl 的 JSON 翻譯器有部分 `<think>` 清理邏輯，但 TSV 與 Novel 翻譯器會在串流期間逐行解析輸出，可能把 thinking 內容誤判為翻譯資料。因此目前最穩定的純設定方案是：

```yaml
stream: false
```

如果日後需要恢復串流，建議在 GalTransl 的 MiniMax 請求中集中加入下列其中一種處理：

- 傳送 `reasoning_split: true`，把 thinking 放入獨立欄位。
- 對 MiniMax-M3 停用 thinking。
- 在共用串流 parser 中忽略 `<think>...</think>`。

上述功能目前不是 GalTransl 後端 profile 可直接設定的欄位，需要小幅程式修改。

## 7. 驗證 Key 與模型

使用全球站 Key：

```bash
export MINIMAX_TOKEN_PLAN_KEY='sk-cp-你的-Subscription-Key'
curl https://api.minimax.io/v1/models \
  -H "Authorization: Bearer ${MINIMAX_TOKEN_PLAN_KEY}"
```

使用中國站 Key 時，把 URL 改為：

```text
https://api.minimaxi.com/v1/models
```

成功時回應的 `data` 應包含可用模型，例如 `MiniMax-M3`。執行完畢後可清除環境變數：

```bash
unset MINIMAX_TOKEN_PLAN_KEY
```

## 8. 與 Sakura 設定的關係

MiniMax 和 Sakura 使用不同的設定區塊：

- MiniMax：`backendSpecific.OpenAI-Compatible`
- Sakura：`backendSpecific.SakuraLLM`

兩者本身不會互相覆蓋，使用 Sakura 翻譯器時不會讀取 MiniMax Token Plan Key。

需要注意的是，GalTransl 桌面端選擇 backend profile 時，該 profile 可能會取代專案的整個 `backendSpecific`。最安全的做法是保留兩個獨立 profile：

- `Sakura 本地模型`
- `MiniMax Token Plan`

執行 Sakura 工作時選 Sakura profile；使用 `ForGal-json`、`ForGal-tsv`、`ForNovel` 或 `GenDic` 時，選 MiniMax profile。

## 9. 常見問題

### API Key 無效或 401

- 確認使用的是 Subscription Key，而不是一般按量付費 API Key。
- 確認全球站 Key 使用 `.io` endpoint，中國站 Key 使用 `.com` endpoint。
- 確認 Token Plan 席位或 Credits 已經生效。

### 模型不存在

- 模型名稱大小寫必須完全一致：`MiniMax-M3`。
- 查詢 `/v1/models`，以帳號實際回傳的模型為準。
- 舊帳號或方案若尚未提供 M3，可暫時使用 `/v1/models` 列出的 M2.x 模型。

### 頻繁出現 429

- 將 `workersPerProject` 降至 `1` 或 `2`。
- 等待約一分鐘後重試短期 RPM／TPM 限制。
- 查看控制台的 5 小時及每週額度窗口。
- 若額度耗盡，可等待重置、使用 Credits，或改用按量付費 API Key。

### 回應包含 `<think>` 或翻譯解析失敗

- 確認 token entry 與 OpenAI-Compatible section 都設定了 `stream: false`。
- 優先使用 `MiniMax-M3`；M2.x thinking 不能停用。
- 如果仍然失敗，需要加入 `reasoning_split` 或統一的 thinking 過濾處理。

## 官方參考文件

- [MiniMax Token Plan：其他 OpenAI／Anthropic-compatible 工具](https://platform.minimax.io/docs/token-plan/other-tools)
- [MiniMax Chat Completions API](https://platform.minimax.io/docs/api-reference/text-chat-openai)
- [MiniMax 模型列表 API](https://platform.minimax.io/docs/api-reference/models/openai/list-models)
- [MiniMax Token Plan FAQ](https://platform.minimax.io/docs/token-plan/faq)
- [中國站 MiniMax Token Plan：其他工具](https://platform.minimaxi.com/docs/token-plan/other-tools)
