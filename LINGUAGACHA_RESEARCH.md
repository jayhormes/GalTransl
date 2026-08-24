# LinguaGacha 調查與 GalTransl 可借鑑設計報告

> 調查日期：2026-08-21  
> LinguaGacha 程式碼基準：`0a1157ad9819f567af73b15fa18d8415160d689c`（README 標示 v0.116.2，2026-08-20）  
> Wiki 基準：`5719f4da2db8f0d2c7e95352de066ed04f46f2ac`

## 1. 摘要

LinguaGacha 已不是單純的「翻譯器加術語表」，而是一套整合下列能力的桌面翻譯工作台：

- 多模型翻譯與術語分析；
- 專案資料、翻譯任務、校對與品質規則管理；
- 文字保護、譯前／譯後替換及格式修復；
- 受控的專案 Agent；
- 多格式輸入輸出與專用格式優化；
- 任務切塊、限流、重試、持久進度與結果檢查。

它對 GalTransl 最有價值的部分，不是某一段翻譯 Prompt，也不是改用相同的 Electron／SQLite 架構，而是以下設計思想：

1. **受控 Agent Workspace**：AI 只讀取快照、準備顯式變更，取得授權後才套用。
2. **確定性處理優先**：完整程式掃描先處理可確定部分，只把開放式語意問題送給 LLM。
3. **動態發現閉環**：種子信號、派生信號與獨立殘差掃描共同決定完成條件。
4. **品質規則使用同一套正式匹配語意**：翻譯、統計與校對不各自實作近似版本。
5. **控制碼先隔離再交給模型**：避免術語抽取與翻譯污染遊戲控制符。

GalTransl 目前已具備 AI Assist provider abstraction、Codex App Server、專案預分析、文字掃描、問題插件、TM 保護、草稿審核與 hash 防舊提案等基礎。因此較合理的方向，是把現有 AI Assist 擴充成通用任務協定，而不是直接複製 LinguaGacha 的完整 Agent 或重寫 GalTransl。

## 2. 調查範圍

本次主要檢查：

- README、產品定位與近期版本；
- Agent runtime 與專案工作區；
- 翻譯、術語分析、切塊與重試管線；
- glossary、text preserve、replacement 與 proofreading；
- 模型抽象、多供應商協定與限制器；
- MTool Optimizer；
- 相關 Wiki 與內建 Agent skills；
- 授權與直接使用程式碼的風險。

本報告只使用 LinguaGacha 專案及 Wiki 等第一方資料進行判斷。

## 3. LinguaGacha 與 GalTransl 的核心差異

| 面向 | LinguaGacha | GalTransl 現況 | 判斷 |
| --- | --- | --- | --- |
| 主要產品形態 | 整合式桌面翻譯工作台 | 翻譯核心、插件、Desktop UI 與逐步擴充的工作流 | 不必重寫成相同架構 |
| Agent | 對話式 Agent，可查詢專案並準備受控變更 | AI Assist 以預定義 review、preprocess、analysis、scan 操作為主 | 可借鑑工作區與任務協定 |
| 專案儲存 | SQLite `.lg`、section revision、transaction | JSON cache、append JSONL、專案檔案與 YAML | 保留現況，補強變更交易語意即可 |
| 預處理知識 | glossary、text preserve、replacement | 稱呼表、視角表、路線圖、GPT／譯前／譯後字典 | GalTransl 分層較適合現有流程 |
| 術語工作流 | Agent 全域發現、正式匹配、結構分組、殘差檢查 | GenDic、AI Assist dictionary draft、scan terms | 可導入發現閉環，不必壓平成 glossary |
| 問題判斷 | 校對 warning 與 Agent 語意審查 | 內建 Problem＋插件＋方向風險＋新增符號檢查 | GalTransl 規則面較豐富，不應取代 |
| 模型接入 | OpenAI、Responses、Google、Anthropic、SakuraLLM API | Sakura、OpenAI 相容、Minimax、Codex App Server 等 | GalTransl 的訂閱／App Server adapter 應保留 |
| 寫入保護 | project revision、workspace change、原子 apply | sourceHash、reviewHash、TM-approved、atomic file replace | 已有基礎，可抽象為 ChangeSet |

## 4. 最值得學習的設計

### 4.1 受控 Agent Workspace

LinguaGacha 的 Agent 不直接取得資料庫或專案檔案的任意讀寫權。核心流程為：

```text
workspace_load
    ↓
完整但唯讀的專案快照
    ↓
workspace_script 查詢、聚合、產生 change
    ↓
使用者確認／規則授權
    ↓
workspace_apply 驗證並提交
```

重要特性：

- 快照包含資料集、限制、允許的變更種類與副作用說明；
- Agent 只能寫入指定的 change、task 或 scratch 區域；
- change 只是提案，不代表已修改專案；
- apply 前會檢查工程 epoch、各 section revision 與資料新鮮度；
- stale 或 revision conflict 時拒絕使用舊快照；
- 多個合法變更在一個 transaction 中提交；
- 無實際差異時不推進 revision；
- 已提交但 UI／cache 同步失敗時明確回報 `committed`，禁止重試寫入。

#### 對 GalTransl 的建議

先不要實作完整自由對話 Agent，可以先把現有 AI Assist 操作抽象成統一協定：

```text
AIAssistTask
├── scope
├── snapshot
├── deterministic_queries
├── proposals
├── validation
└── apply
```

建議的第一版資料範圍：

- cache items：原文、譯文、speaker、problem、proofread 狀態；
- 問題判斷與插件輸出；
- GPT／譯前／譯後字典；
- 稱呼表、視角表、路線圖；
- AI Assist scan 的 rating 與 terms；
- 專案設定中允許 AI 使用的欄位。

建議允許的 change 類型：

- `cache_translation_patch`；
- `preprocess_override_patch`；
- `dictionary_patch`；
- `analysis_artifact_patch`；
- `problem_annotation_patch`。

每種 change 應明確限定可寫欄位，並保留現有 `sourceHash`、`reviewHash`、TM-approved 保護及 atomic replace。

### 4.2 確定性程式處理優先於 LLM

LinguaGacha 的 Agent workflow 明確要求：

1. 先對固定範圍執行完整、可重現的程式掃描；
2. 只把剩餘需要語意判斷的候選分組送給模型；
3. 模型審查組只代表 context batch，不等於技術提交單元；
4. 全量程式處理不能被 Top-N 或模型上下文限制代替。

這種做法很適合 GalTransl 目前的成本路由：

```text
規則／詞表／正規式／字面匹配
    ↓
小模型或本地模型分類
    ↓
高階模型只處理剩餘語意問題
    ↓
人工核准
```

GalTransl 已有相同方向，但目前各功能仍較分散。下一步應把每次 AI Assist 任務的範圍、確定性掃描結果、LLM 候選與最終處置統一紀錄。

### 4.3 動態發現閉環與獨立殘差掃描

LinguaGacha 的翻譯審查不把既有 warning 當作全部問題。它採用：

```text
warning／分散樣本
    ↓
seed probes
    ↓
候選審查
    ↓
從真實新模式產生 derived probes
    ↓
候選收斂
    ↓
一次不同方向的 residual scan
    ↓
變更／保留／未決
```

其完成條件不是「已處理現有 flag」，而是：

- 初始可程式掃描已完整執行且沒有截斷；
- 所有實際候選都有處置；
- 可執行的派生掃描已耗盡；
- 獨立殘差檢查已完成；
- 寫入已有真實回執，或明確停在等待授權。

#### 對 `ScanJobManager` 的建議

目前掃描固定輸出 R/G 與語彙候補，可以逐步加入：

- 種子信號：
  - 姓名與術語譯法分歧；
  - 控制符、標記與符號不一致；
  - 否定、數量、授受、使役、被動；
  - 說話者、人稱與稱呼；
  - 全半形、異常短譯、原文未翻譯；
  - 專案內同型結構或同系列名稱。
- 候選佇列：每個候選只能處置一次，狀態為修改、保留或人工確認。
- 派生信號：只能由具體證據產生，不能要求模型自由發明無法定位的方向。
- 殘差掃描：從尚未成為候選的文件、位置與文本形態取樣一次。
- 回執：紀錄掃描範圍、命中數、是否耗盡、是否截斷與代表證據。

這能同時強化使用者流程中的步驟 0 與步驟 2。

### 4.4 控制碼偽名化與術語抽取防污染

LinguaGacha 在術語分析前，會把特定控制碼暫時替換成不易被模型當成控制碼或術語的假名，模型輸出後再驗證與還原。

這個概念可泛化成：

```text
原文
  → 找出受保護 span
  → 轉成 opaque placeholder
  → LLM 抽取／分析
  → 驗證候選
  → 還原 placeholder
  → 確認候選真實存在於原文
```

#### GalTransl 應採取的規則

- 受保護 span 應由 file plugin、文字保護規則或控制符解析器提供；
- 不能單純遮蔽所有標點，因為 `/`、`・` 等也可能是自然文本；
- 含未知 placeholder 的候選直接拒絕；
- placeholder 與自然詞混合而無法安全還原時轉人工確認；
- 還原後的 `src` 必須在原始 source field 真實連續出現；
- 控制碼可以建立明確的自映射保護規則，但不能被模型自行發明翻譯。

這不只防止控制碼進入字典，也能減少 `/`、標籤與格式片段污染語彙候補。

### 4.5 取消 `/` 的資料層歧義

GalTransl GPT 字典目前允許以 `/` 表達多個候選譯名。即使已新增格式檢查與「候選分隔符直出」問題判斷，資料格式本身仍同時讓 `/` 具有：

- 原文／譯文中的真實符號；
- 多候選的分隔符。

LinguaGacha 的 glossary 只保存單一固定 `dst`，需要依上下文選擇時使用 `info` 指示模型。GalTransl 不必完全放棄多候選，但適合把內部形狀改為：

```json
{
  "source": "原詞",
  "targets": ["譯名一", "譯名二"],
  "note": "適用條件"
}
```

相容策略：

- 舊 TXT 在讀取邊界解析成 `targets`；
- 驗證、問題判斷與 UI 使用陣列，不再反覆 split `/`；
- 只有生成 Sakura／GPT Prompt 時才依目標格式渲染；
- 若譯名本身需要 `/`，新格式可以無歧義保存；
- 寫回舊格式時若無法安全表示，應阻止或要求改用 JSON／TSV escaped format。

### 4.6 欄位級術語套用狀態

LinguaGacha 將術語來源欄位與對應譯文欄位分開：

```text
src      → dst
name_src → name_dst
```

並將套用結果收斂為：

- `none`：此項沒有需要檢查的術語；
- `applied`：所有相關欄位都套用；
- `partial`：只套用部分；
- `missing`：全部未套用。

GalTransl 目前的「字典使用」已能區分未使用與譯後處理破壞，下一步可再細化為：

- 正文術語未使用；
- 姓名術語未使用；
- 多次／多欄位只有部分使用；
- `pre_dst` 已使用但 `post_dst` 被譯後處理破壞；
- 多候選中模型輸出整個分隔符字串；
- 條件式術語在本次上下文並不適用。

UI 可用穩定 entry ID 篩選並呈現術語來源、目標與實際未套用欄位，AI Assist 也能只修正真正缺失的部分。

### 4.7 翻譯與問題判斷共用規範化文字視圖

LinguaGacha 的翻譯與校對會共用相同的逐行來源準備順序，包括：

- Ruby 清理；
- 空白與前後綴處理；
- text preserve；
- 譯前 replacement；
- 保護片段樣本。

這能避免翻譯器以一種文字判斷、校對器卻用另一種近似文字回推。

GalTransl 可建立共享物件：

```python
NormalizedTranslationView(
    raw_source,
    model_source,
    raw_translation,
    final_translation,
    protected_segments,
    control_tokens,
    replacement_trace,
)
```

內建 Problem 與插件統一讀取這個 view，才能明確區分：

- 模型翻譯錯誤；
- GPT 字典沒有使用；
- 譯前／譯後字典造成的改變；
- 專案主動設定的全半形政策；
- 控制符在哪個階段被破壞；
- AI Assist 修正的是原始譯文還是最終預覽。

### 4.8 MTool 長句／短句關聯優化

LinguaGacha 的 MTool Optimizer 會：

1. 找出含換行的完整長句；
2. 找出原文等於其中一行的重複短句；
3. 短句先跳過翻譯；
4. 翻譯完整長句；
5. 將長句譯文按行回填短句。

優點是短句不會因缺少主語、受詞或前後語素而誤譯，也能減少重複請求。

風險是源語與目標語語序不同時，逐行回填可能錯位。因此 GalTransl 若實作，應做成 `file_i18n_json` 專用、預設關閉的插件，並要求：

- 保存 parent-child 對應證據；
- 只在一個完整長句能唯一對應短句時使用；
- 回填後重新執行問題判斷；
- 行數不一致、空行或語序合併時轉人工檢查；
- 不影響 VNT／SE 等本來就有較完整上下文的格式。

### 4.9 串流退化即時終止

LinguaGacha 在 LLM client 串流期間偵測：

- 單字符連續重複；
- ABAB 雙字符循環；
- ABCABC 三字符循環。

超過門檻即中止請求並交給重試流程，而不是等模型耗完輸出額度。

GalTransl 已有「詞頻過高」問題檢查，但那是在結果生成後。可以把相同概念加入 `BaseTranslate.ask_chatbot` 的串流層，提早停止明顯退化輸出，節省時間與 Token。此功能只應判定傳輸結果退化，不直接修改譯文。

## 5. GalTransl 已有、不需照搬的能力

### 5.1 分層專案知識

GalTransl 已將下列資料分開管理：

- 稱呼表；
- 視角表；
- 路線圖；
- GPT 字典；
- 譯前字典；
- 譯後字典。

這比把全部資訊放入單一 glossary 更適合人稱、視角與路線相關翻譯。應維持分層資料模型，只讓 Agent 在需要時聯合查詢。

### 5.2 AI Assist 寫入保護

目前已包含：

- 專案分析草稿的 `sourceHash`；
- 譯文修正提案的逐項 `reviewHash`；
- preprocess fingerprint；
- TM-approved 保護；
- suggestion 控制符與換行驗證；
- atomic file replacement；
- 草稿、人工選取與發布分離。

因此不需要先引入 SQLite 才能實作受控 Agent，只需把現有機制抽象到通用 ChangeSet。

### 5.3 問題判斷與插件

GalTransl 已有或近期補強：

- 譯文崩壞；
- 原文未翻譯；
- 異常短譯；
- 字典未使用／譯後處理破壞；
- `/` 候選分隔符直出；
- 全半形不一致；
- 控制符與換行；
- 日文／韓文／英文殘留或引入；
- 獨白男「他」；
- 方向風險插件；
- TM-approved 行跳過問題標記。

LinguaGacha 的內建 proofreading warning 種類比較窄，不應用它取代 GalTransl 的問題系統。值得學的是共用匹配語意、候選發現閉環與 UI 呈現方式。

### 5.4 GenDic 與翻譯重試

GalTransl 已具備：

- 候選譯名投票；
- 已有字典去重；
- 稀有詞加權與名字優先；
- set cover 選擇分析片段；
- 多 worker；
- API retry；
- 智慧拆分與單句重試；
- 全域 RPM 控制。

LinguaGacha 的 TaskPlanner 可以作為架構參考，但不是需要整套替換的缺口。

### 5.5 Provider 與訂閱工具

LinguaGacha 主要使用 OpenAI、Google、Anthropic、SakuraLLM 等 API 協定。GalTransl 已另外支援 Codex App Server 類型的訂閱工具橋接，並將 AI Assist 命名為供應商中立能力。

因此：

- 不應改回綁定 Codex 的名稱或協定；
- Agent task protocol 應位於 provider 上層；
- App Server 與 OpenAI-compatible provider 都只負責 `generate_json`／對話能力；
- gpt-5.6-luna、較高階 GPT、Claude 或其它工具應共用相同的專案權限與提案驗證。

## 6. 不建議直接學習或照搬的部分

### 6.1 不全面改寫專案儲存

LinguaGacha 使用 SQLite `.lg`、WAL、section revision 與 transaction，適合它的新架構，但 GalTransl 若為此全面改寫 cache 與插件介面，成本與回歸風險過高。

目前應優先建立：

- manifest／hash；
- ChangeSet；
- apply guard；
- per-file atomic write；
- 部分失敗時的清楚回執。

只有未來確定要支援多人同時編輯或跨多檔案強原子交易，才值得評估資料庫化。

### 6.2 不讓 Agent 直接自由執行檔案與 Shell

LinguaGacha 雖有 Agent script，但它在無 Node、無 Shell、無網路、限制路徑的 Chromium sandbox 執行。GalTransl 不應把 Codex App Server 的一般檔案工具直接開放給專案 Agent。

AI Assist 應只取得 GalTransl 提供的領域 query 與 change API。

### 6.3 不自動覆蓋人工成果

LinguaGacha 有多種自動 fixer，例如控制碼、數字、全半形標點修復。GalTransl 的流程以 TM-approved 與 `proofread_dst` 為人工成果核心，比較適合：

- 自動修復只處理可逆且有完整證明的結構錯誤；
- 其它問題先產生 proposal；
- 人工譯文與 TM-approved 預設不可覆蓋；
- 修正後重新執行問題判斷。

### 6.4 不直接採信速度與品質宣稱

README 的「一分鐘一本小說」「五分鐘一部遊戲」「最優翻譯品質」屬產品宣傳，未提供可重現的共同基準，不應用來決定 GalTransl 的模型或架構選擇。

## 7. 建議實作路線

### Phase 1：抽取安全與字典資料模型

目標：先解決控制碼、格式符號及 `/` 歧義。

- 建立 protected span／opaque placeholder 工具；
- 接入 GenDic 與 AI Assist scan；
- 術語候選還原與原文存在性驗證；
- GPT 字典內部改用 `targets: list[str]`；
- 保留舊 TXT 相容讀取；
- 新增混合 placeholder、真實斜線譯名、控制碼自映射測試。

### Phase 2：AI Assist 發現閉環

目標：讓步驟 0 與問題判斷不再只依賴固定 prompt 或既有 flag。

- 定義 probe、candidate、disposition、evidence；
- 先執行固定的 deterministic probes；
- LLM 只審查候選；
- 允許從具體模式產生一次性 derived probe；
- 完成一次 residual scan；
- 支援中斷續跑與每批持久化；
- UI 顯示完整範圍、候選數、修改／保留／未決數。

### Phase 3：AI Assist Snapshot／ChangeSet／Apply

目標：把固定 AI 功能轉成供應商中立的可組合任務。

- 統一 snapshot manifest；
- 定義允許的 query 與 change schema；
- 延用 sourceHash／reviewHash；
- 加入跨檔案 proposal validation；
- apply 回傳 applied、skipped、stale、committed；
- UI 在套用前展示差異與影響範圍。

### Phase 4：對話式 AI Assist

目標：在安全協定上提供自然語言任務，而不是讓聊天模型直接碰檔案。

可支援的任務例：

- 「找出這條路線稱呼不一致的地方」；
- 「檢查所有 G 級方向風險行，但不要動 TM-approved」；
- 「掃描未入典角色名並整理成草稿」；
- 「檢查這個問題群，產生 `proofread_dst` 提案」；
- 「找出控制符被字典或譯後處理破壞的階段」。

模型只負責選擇任務、解釋結果與處理語意候選；真正資料操作仍由 GalTransl query／apply 執行。

### Phase 5：格式專用優化與串流保護

- 選配的 MTool parent-child optimizer；
- 串流重複退化偵測與早停；
- 更精確的 token-based batch planner；
- 模型 request／usage／retry 的統一診斷。

## 8. 建議優先順序

綜合收益、修改規模與現有架構，建議順序如下：

1. **控制碼／結構片段偽名化**；
2. **GPT 字典 `targets[]` 內部結構化**；
3. **ScanJobManager 的 seed／derived／residual 閉環**；
4. **統一 AI Assist Snapshot／ChangeSet／Apply**；
5. **欄位級術語套用狀態**；
6. **共用 NormalizedTranslationView**；
7. **MTool Optimizer 插件**；
8. **完整對話式 Agent**。

前兩項能直接降低字典與符號破壞風險；第三、四項會成為 AI Assist 長期擴充的骨架；完整聊天 Agent 應放到安全資料協定穩定之後。

## 9. 授權注意事項

在本次檢查的 LinguaGacha commit 中沒有發現 `LICENSE` 或 `COPYING` 檔案。README 另外要求：

- 使用 LinguaGacha 翻譯時在作品資訊或發布頁註明；
- 涉及商業行為或收益時先聯絡作者取得授權。

因此本報告只建議學習概念與設計方法，不應直接複製其程式碼、內建 Prompt、skills 或資源檔案。

## 10. 第一方參考資料

- [LinguaGacha README（調查 commit）](https://github.com/neavo/LinguaGacha/blob/0a1157ad9819f567af73b15fa18d8415160d689c/README.md)
- [Agent Runtime 設計](https://github.com/neavo/LinguaGacha/blob/0a1157ad9819f567af73b15fa18d8415160d689c/docs/AGENT_RUNTIME.md)
- [Backend 與專案寫入邊界](https://github.com/neavo/LinguaGacha/blob/0a1157ad9819f567af73b15fa18d8415160d689c/docs/BACKEND.md)
- [翻譯審查 skill](https://github.com/neavo/LinguaGacha/blob/0a1157ad9819f567af73b15fa18d8415160d689c/resource/agent/skill/translation-review/SKILL.md)
- [品質規則工作流 skill](https://github.com/neavo/LinguaGacha/blob/0a1157ad9819f567af73b15fa18d8415160d689c/resource/agent/skill/quality-rule-workflow/SKILL.md)
- [術語領域規則 skill](https://github.com/neavo/LinguaGacha/blob/0a1157ad9819f567af73b15fa18d8415160d689c/resource/agent/skill/glossary-rules/SKILL.md)
- [術語匹配與欄位級套用](https://github.com/neavo/LinguaGacha/blob/0a1157ad9819f567af73b15fa18d8415160d689c/src/shared/quality/glossary.ts)
- [控制碼偽名化](https://github.com/neavo/LinguaGacha/blob/0a1157ad9819f567af73b15fa18d8415160d689c/src/shared/text/text-fakename-injector.ts)
- [翻譯預處理](https://github.com/neavo/LinguaGacha/blob/0a1157ad9819f567af73b15fa18d8415160d689c/src/backend/engine/work-unit/pipeline/translation-pre-pipeline.ts)
- [翻譯後處理與修復](https://github.com/neavo/LinguaGacha/blob/0a1157ad9819f567af73b15fa18d8415160d689c/src/backend/engine/work-unit/pipeline/translation-post-pipeline.ts)
- [校對判斷](https://github.com/neavo/LinguaGacha/blob/0a1157ad9819f567af73b15fa18d8415160d689c/src/shared/proofreading/proofreading-evaluator.ts)
- [任務切塊與重試規劃](https://github.com/neavo/LinguaGacha/blob/0a1157ad9819f567af73b15fa18d8415160d689c/src/backend/engine/planning/task-planner.ts)
- [串流退化偵測](https://github.com/neavo/LinguaGacha/blob/0a1157ad9819f567af73b15fa18d8415160d689c/src/backend/llm/llm-client-degradation-detector.ts)
- [LinguaGacha Wiki：Glossary](https://github.com/neavo/LinguaGacha/wiki/Glossary)
- [LinguaGacha Wiki：Text Preserve](https://github.com/neavo/LinguaGacha/wiki/TextPreserve)
- [LinguaGacha Wiki：MTool Optimizer](https://github.com/neavo/LinguaGacha/wiki/MToolOptimizer)
