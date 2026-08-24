# KeywordGacha 術語表流程調查報告

## 調查範圍

- 專案：[neavo/KeywordGacha](https://github.com/neavo/KeywordGacha)
- 檢查版本：`140a402df844f0baa7b70ebc7495db4e20cdd559`
- 報告更新：2026-08-21
- GalTransl 對照基準：`2e4dae5`
- 調查目的：分析 KeywordGacha 產生術語表的流程，以及 GalTransl 可以學習或整合的部分。

## 結論

KeywordGacha 最值得 GalTransl 學習的不是某一段 prompt，而是它將術語提取做成一條可重複的資料流程：

> 全 corpus 分塊抽取 → 聚合候選 → 回查全文統計與例句 → 人工挑選 → 匯出術語表

GalTransl 應保留現有的稱呼表、視角表、路線圖、字典池和人工審核架構，再吸收 KeywordGacha 的「全文分塊、候選投票、全文回查」，而不是把所有關係資料壓成單一平面術語表。

後續核對 GalTransl 現況後，結論進一步收斂為：文本掃描已提供全文分窗與增量寫入的跑道，現在不應另造一條平行管線；最優先工作是補上嚴格抽取契約、逐行長詞優先、精確全文計數、canonical/surface-form 分離，以及可靠的候選資料模型。

## KeywordGacha 的實際做法

### 1. 精簡且嚴格的術語抽取契約

KeywordGacha 要求模型：

- 只抽取具有獨特性的詞，不收常見詞或已有約定俗成譯法的詞。
- 正確判斷術語邊界，不把稱呼、稱謂、頭銜與職位黏進角色名稱。
- 將術語分為男性人名、女性人名、未知性別人名、地名、家族、組織、特殊物品、特殊生物與其他。
- 固定輸出 `{src, dst, type}` JSONL。

這比「請幫我產生字典」更精確，也降低模型產生常見詞、完整句子或邊界錯誤的機率。

參考：[KeywordGacha 預設術語抽取 prompt](https://github.com/neavo/KeywordGacha/blob/140a402df844f0baa7b70ebc7495db4e20cdd559/resource/prompt/zh/base.txt)

### 2. 全文分塊，而不是只做一次抽樣

KeywordGacha 會按 token 數、行數和檔案邊界切塊，逐塊送給模型。因此，長篇文本中的同一個專名可能在不同 chunk 被模型觀察與提案多次。

參考：[分塊邏輯](https://github.com/neavo/KeywordGacha/blob/140a402df844f0baa7b70ebc7495db4e20cdd559/module/CacheManager.py#L150-L190)

GalTransl 現在的 AI Assist 字典分析以 `maxLines` 和 `maxChars` 從各檔案抽樣，成本較低，但可能漏掉：

- 後期路線才出現的角色。
- 低頻但重要的專有名詞。
- 同一角色在不同路線的稱呼差異。
- 只有少數關鍵場景才能判斷的性別與關係。

### 3. 保留多次模型意見

KeywordGacha 會聚合相同 `src` 的結果：

- `dst` 採用出現次數最多的候選。
- `type/info` 也進行多數決。
- 同時保留 `dst_choices` 與 `info_choices`。
- 回到全 corpus 計算出現次數與收集例句。
- 先處理長詞，並遮蔽已命中的父詞，降低長短詞重複計算。

例如，處理「ヴォルフレード」後，不應讓其子字串「ヴォルフ」再錯誤命中同一段文字。

參考：[術語聚合與全文回查](https://github.com/neavo/KeywordGacha/blob/140a402df844f0baa7b70ebc7495db4e20cdd559/module/Engine/NERAnalyzer/NERAnalyzer.py#L381-L522)

GalTransl 已有 `confidence` 與可核對 evidence，但目前還沒有：

- 多 chunk 投票數。
- 候選譯名與候選類型清單。
- 全文實際命中數。
- 術語所在檔案與路線。
- 長詞、短詞和別名的包含關係。

### 4. 保留說話者上下文

KeywordGacha 會把說話者名稱注入為 `【角色名】台詞`，以改善人名辨識與性別判斷。

參考：[說話者注入流程](https://github.com/neavo/KeywordGacha/blob/140a402df844f0baa7b70ebc7495db4e20cdd559/module/Engine/NERAnalyzer/NERAnalyzerTask.py#L41-L67)

GalTransl 的 `CorpusLine` 已有 `speaker`、`filename` 與 `index`，因此不必改成普通字串；保留結構化欄位更有利於證據回查、關係推導與後續問題判斷。

### 5. 以正規化提高術語合併率

KeywordGacha 在抽取前會把全形英數字轉為半形，減少同一術語因字元形式不同而被分裂。

參考：[Normalizer](https://github.com/neavo/KeywordGacha/blob/140a402df844f0baa7b70ebc7495db4e20cdd559/module/Normalizer.py#L9-L91)

GalTransl 不應直接覆寫原文，因為專案已支援全形／半形一致性檢查。建議同時保存：

- `canonical_source`：供術語合併，例如 `Ｖｅｒ１` 正規化為 `Ver1`。
- `surface_forms`：原文實際出現的各種形式。
- `width_policy`：`preserve` 或 `normalize`。
- 未被正規化覆寫的原始 evidence。

## 「人稱矯正、角色關係引導」的評估

KeywordGacha README 宣稱高品質術語表可以達成名詞統一、人稱矯正與角色關係引導。這個方向是正確的，但 README 的說法比目前的預設資料結構更強。

預設輸出只有：

```json
{
  "src": "角色名",
  "dst": "譯名",
  "type": "男性人名"
}
```

它能讓下游翻譯模型知道角色性別，間接降低「他／她」錯誤；但預設結構沒有明確表達：

- 誰對誰說話。
- 兩人的關係。
- 角色自稱。
- 對特定角色的稱呼。
- 路線限定關係。
- 當前敘事視角。

因此，「角色關係引導」更像術語表的使用理念，而不是 KeywordGacha 已建立完整角色關係圖的證據。

GalTransl 應維持不同資料層：

| 資料 | 適合存放位置 |
| --- | --- |
| 人名、地名、物品固定譯名 | 術語表／GPT 字典 |
| 性別、別名、自稱、第三人稱 | 角色資料 |
| A 對 B 的稱呼 | 稱呼表 |
| 當前敘事主體 | 視角表 |
| 只在特定路線成立的關係 | 路線圖 |
| 翻譯時需要的簡短提示 | 由上述資料動態編譯產生 |

## GalTransl 現有文本掃描的再評估

GalTransl 已有 `ScanJobManager`，因此不需要另建一條全文分塊基建。但現有實作只完成 KeywordGacha 流程的一部分。

| 能力 | 目前狀態 | 說明 |
| --- | --- | --- |
| 全 corpus 逐檔分窗 | 已有 | `build_windows` 會遍歷已選檔案的全部行 |
| 增量寫入 | 已有 | 每 25 窗原子寫入 `ratings.json` 與 `terms.json` |
| 幻覺過濾 | 已有 | 候選必須真實出現於當前窗口 |
| 精確全文計數 | 未有 | 目前 `count` 是模型在幾個視窗回傳過該詞，不是實際 occurrence 數 |
| 精確例句位置 | 未有 | 目前 example 記錄視窗第一行，不一定是詞實際出現的行 |
| 長詞優先與子字串遮蔽 | 未有 | 目前以裸字串 key 聚合 |
| 真正的中斷續掃 | 未有 | 停止後會保留部分結果，但重掃檔案時會先清空該檔結果並從頭開始 |
| `sourceHash` 失效防護 | 未有 | 掃描結果不會偵測 corpus 已變更 |
| 人工接受／拒絕／發布 | 部分 | UI 可跳轉例句與複製未入典詞，尚無結構化審核狀態 |

相關程式：

- [文本掃描與聚合](./GalTransl/AIAssist/scan.py)
- [掃描候選 UI](./desktop/src/pages/ProjectCachePage.tsx)

### 長詞優先不能等於全域刪除子詞

如果原文同時包含：

```text
A 行：オチンチンを触る
B 行：チンチンが痛い
```

正確結果應為：

- `オチンチン` 在 A 行命中。
- A 行裡被父詞覆蓋的 `チンチン` 不重複計數。
- `チンチン` 在 B 行獨立出現，因此仍要保留。

建議做「逐行最長 span 優先」：

1. 聚合全部唯一候選。
2. 依詞長降序回到 corpus 搜尋精確位置。
3. 每行維護已佔用字元區間。
4. 子詞與已接受父詞的 span 重疊時不重複計數。
5. 子詞在其他行或非重疊位置出現時仍保留。
6. 保存 `filename/index/start/end` 而不只保存視窗第一行。

以目前 `terms.json` 的彙總資料，`load_scan_results` 無法準確還原 span。實作時應重新載入 corpus 做確定性回查，或在掃描階段就保存精確 span。

### 嚴格抽取契約

現有 prompt 已限定擬聲詞、淫語俗語、特殊暱稱與口癖，但仍需要補上：

- 只收作品特有或值得跨句固定的詞。
- 排除一般物品、衣物、食品、交通工具與約定俗成常見詞。
- 輸出「最短但完整」的詞語邊界。
- 不包含前後標點、普通稱謂與敬稱。
- 不輸出另一候選的殘缺前綴。
- 不確定時不輸出。

修改後必須先用 vocab 測試集比較 recall、precision、邊界正確率與每窗候選數，不能只看候選數下降。

### 全半形檢查不等於 canonical 聚合

`全半角不一致` 只負責翻譯後 QA，不會合併掃描候選。聚合層仍需要 canonical key，但不建議無條件對完整術語做 NFKC，以免同時改動半形片假名、圈號或作品刻意字形。

初期可只正規化英文字母與數字，並同時保留：

- `canonical_term`
- `surface_forms`
- 各 surface form 的出現數
- `width_policy`
- 未被覆寫的原始 evidence

### 候選投票必須分成兩種指標

- `support_count`：多少個視窗或原文位置支持它是術語。
- `target_votes`：分類／翻譯模型對某個譯名投了幾票。

兩者不可混為同一個 `count`。譯名投票應與本地 1.5B 或其他裁決層一起實作，並將有衝突的候選再交給 `gpt-5.6-luna (max)`。

### 應將 ScanJobManager 抽象為共用跑道

目前 `ScanJobManager` 寫死了 R/G 分級、SFX／俗語 prompt、輸出 schema、結果檔與 fail-closed 政策。字典抽取不應直接塞進相同 prompt，以免降低已驗證的分級品質。

建議抽成 `WindowScanRunner`，再分為：

- `rating_vocab`：現有 R/G 與 SFX／俗語掃描。
- `entity_terms`：人名、地名、組織與物品。
- `dictionary_enrichment`：候選譯名、類型與性別。
- 未來可加 `pronoun_risk`。

各 analyzer 擁有自己的 prompt、schema、結果檔與失敗政策，但共用 corpus 載入、分窗、provider、job 狀態、checkpoint、stop/resume、source hash 與原子寫入。

### 說話者注入的邊界

現有 R/G 與 SFX 掃描已在不注入說話者的設計下取得良好分級測試，不應為了學習 KeywordGacha 而修改現有模式。

只有未來的 `entity_terms` 與角色關係分析模式才需要說話者資訊，且應當作結構化 metadata 傳入，不必改寫原文字串。

## 修正後的 GalTransl 建議實作順序

### P0：補強現有掃描的候選品質

1. 加入嚴格抽取契約。
2. 建立 vocab 回歸測試，特別覆蓋常見詞噪聲與長短詞邊界。
3. 實作全 corpus 精確回查與逐行長詞 span 優先。
4. 將視窗支持數、實際 occurrence 數與被父詞覆蓋數分開保存。
5. 加入 canonical key 與 surface forms，但不覆寫原文。

### P1：把掃描跑道變成可重用基建

1. 將 `ScanJobManager` 的作業管理與特定 prompt/schema 拆開。
2. 加入 source hash、prompt 版本、window key 與已完成視窗 checkpoint。
3. 實作真正的 stop/resume，而不是重掃時從頭開始。
4. 建立 `entity_terms` 模式，複用現有 corpus 與 provider 基建。
5. 將掃描候選接到現有草稿／審核／發布層。

### P1：角色知識層

當字典掃描確認人名後，再分析：

- `gender`
- `aliases`
- `self_reference`
- `third_person_pronoun`
- `relations`
- `route_scope`
- `evidence`

角色關係不應只寫在 GPT 字典 note；應有結構化資料，再動態產生翻譯 prompt 或問題判斷規則。

### P2：本地裁決、候選投票與成本分流

1. 用規則、現有掃描或可選 NER 從全 corpus 產生候選。
2. 用本地 1.5B 或其他小模型草擬類型、性別與譯名。
3. 保留 `target_choices` 與 `target_votes`。
4. 只將譯名、性別或關係衝突送給 `gpt-5.6-luna (max)` 仲裁。
5. R 級候選預設留在本地路由。

### P2：人工審核與翻譯後回饋

- UI 支援接受、拒絕、合併、建立別名與指定匹配優先級。
- 高頻高一致候選可批次核可；高頻衝突候選優先人工決策。
- 記錄字典未使用、候選分隔符直出、譯後處理破壞等問題。
- 將核可 `proofread_dst` 與 approved TM 當作新證據。
- 回饋候選真實接受率與誤報率，將反覆被否決的候選降權。

## 建議的術語候選格式

```json
{
  "source": "ヴォルフレード",
  "canonical_source": "ヴォルフレード",
  "surface_forms": {
    "ヴォルフレード": 46
  },
  "target": "沃爾弗雷德",
  "type": "male_character",
  "window_support_count": 18,
  "occurrence_count": 46,
  "contained_count": 0,
  "parent_terms": [],
  "files": ["route_a.json", "common.json"],
  "routes": ["common", "route_a"],
  "target_candidates": [
    {"value": "沃爾弗雷德", "votes": 5, "model": "local-1.5b"},
    {"value": "沃爾夫雷德", "votes": 2, "model": "local-1.5b"}
  ],
  "evidence": [
    {"filename": "route_a.json", "index": 52, "start": 8, "end": 16}
  ],
  "confidence": 0.86,
  "status": "human_review"
}
```

## neavo 預處理模型對 GalTransl 的適用性

調查 [neavo 的 Hugging Face 帳號](https://huggingface.co/neavo) 後，目前共有五個相關模型。真正適合直接試驗的只有專用 NER 與 1.5B GGUF；其餘為微調底座。

| 模型 | 建議 | GalTransl 用途 | 限制 |
| --- | --- | --- | --- |
| [`keyword_gacha_multilingual_ner`](https://huggingface.co/neavo/keyword_gacha_multilingual_ner) | 最值得 POC | 全 corpus 的人名、地名、組織、物品候選 | 不會翻譯，沒有性別與角色關係；約 910 MB，需 PyTorch/Transformers |
| [`keyword_gacha_llm_1.5b_multilingual`](https://huggingface.co/neavo/keyword_gacha_llm_1.5b_multilingual) | 可選 | 本地候選類型、性別與譯名草擬 | 模型較舊且只有 1.5B；預設偏簡體中文；未標明授權 |
| [`keyword_gacha_multilingual_base`](https://huggingface.co/neavo/keyword_gacha_multilingual_base) | 不直接使用 | 自行訓練 ACGN 人稱、關係或術語分類器的底座 | Masked LM，未微調無法直接完成下游任務；未標明授權 |
| [`modern_bert_multilingual`](https://huggingface.co/neavo/modern_bert_multilingual) | 只在要訓練新模型時使用 | 可合法散布的通用中英日韓分類器底座 | 沒有 GalTransl 專用下游能力 |
| [`modern_bert_multilingual_nodecay`](https://huggingface.co/neavo/modern_bert_multilingual_nodecay) | 不建議直接使用 | 繼續預訓練或領域退火 | 是訓練中間 checkpoint |

### keyword_gacha_multilingual_ner

此模型是 `ModernBertForTokenClassification`，Apache-2.0 授權，支援中、英、日、韓，使用 BIO 標籤：

- `PER`：姓名。
- `LOC`：地點與建築。
- `ORG`：組織、家族與種族。
- `PRD`：物品、食品與工具。

參考：[NER 標籤設定](https://huggingface.co/neavo/keyword_gacha_multilingual_ner/blob/main/config.json)

它的定位應是 `entity_terms` 的本地高召回候選產生器，不能直接寫入 GPT 字典。輸出人名後，再定向收集該角色的代表上下文，交給本地 1.5B 或 `gpt-5.6-luna (max)` 做性別、類型、譯名與關係分析。

模型卡宣稱與人工術語表比較時有 90%–95% 實務準確率，但公開 `trainer_state.json` 記錄的最高 micro F1 約為 0.754，其中 PER F1 約 0.870，LOC/ORG/PRD 顯著較低。這兩者不是同一指標，不能直接比較；GalTransl 必須用 `biniku` 與人工字典自行測量 recall、precision 與 span 正確率。

參考：[NER trainer state](https://huggingface.co/neavo/keyword_gacha_multilingual_ner/blob/main/trainer_state.json)

### keyword_gacha_llm_1.5b_multilingual

此模型是約 1.27 GB 的 Q6_K_M GGUF，基於 Sakura/Qwen2.5 1.5B。它的專用任務為：

- 輸入一個目標詞與相關上下文。
- 判斷姓名、家族、地點、組織、物品或事件。
- 判斷男、女或無法判斷。
- 草擬中文譯名。

它可通過 llama.cpp 的 OpenAI-compatible server 接到 AI Assist，適合 R 級不上雲的本地初判。但不應當作最終翻譯器或複雜關係推理器，且模型頁面沒有標示明確授權，未釐清前不應隨 GalTransl 打包散布。

### 與現有掃描的關係

現有 `rating_vocab` 掃描只收 SFX、淫語俗語、特殊暱稱與口癖，並不抽取一般人名、地名、組織與物品。因此專用 NER 仍有窄但清楚的價值，但優先級低於現有聚合層修正。

目前新版 KeywordGacha 已不再將 Transformers 或這個 NER 列為 runtime 依賴，而是直接使用 LLM 抽取。因此，採用 NER 應被視為 GalTransl 的獨立 POC，而不是照搬 KeywordGacha 當前的執行方式。

參考：

- [KeywordGacha 目前 runtime 依賴](https://github.com/neavo/KeywordGacha/blob/140a402df844f0baa7b70ebc7495db4e20cdd559/requirements.txt)
- [KeywordGacha 目前 LLM 抽取流程](https://github.com/neavo/KeywordGacha/blob/140a402df844f0baa7b70ebc7495db4e20cdd559/module/Engine/NERAnalyzer/NERAnalyzerTask.py#L82-L100)

## GalTransl 應保留的優勢

GalTransl 現有 AI Assist 已有幾項比 KeywordGacha 更穩健的設計：

- evidence 必須能對應目前 corpus 的 `filename/index`。
- 以 `sourceHash` 防止舊草稿套用到新版文本。
- 草稿、人工審核與發布階段分離。
- GPT、譯前、譯後字典有明確分類。
- 稱呼、視角、路線並未全部塞入平面術語表。
- 可將草稿保留為人工精修介面，而不直接改寫專案檔案。

上述優勢目前主要存在於 `ProjectAnalysisService` 的 artifact 路徑；如果將全文掃描接成字典候選來源，必須顯式把 source hash、精確 evidence、審核狀態與發布驗證帶進掃描路徑，不能假設 `ScanJobManager` 已自動獲得這些保護。

## 對 90%+ 命中率的評估

KeywordGacha README 宣稱，從隨機作品測試並與人工詞表比較時，命中率約為 90%+。但公開資料沒有說明：

- 測試作品與詞條數。
- 命中率實際是 recall、precision 或兩者的其他定義。
- 是否同時檢查譯名正確性、類型正確性與關係正確性。
- 人工詞表的製作標準。

程式內的 `TestHelper` 主要比較人工詞表與模型結果的 key 集合交集，不能單獨證明譯名或角色關係品質。

參考：

- [README 的 90%+ 說明](https://github.com/neavo/KeywordGacha/blob/140a402df844f0baa7b70ebc7495db4e20cdd559/README.md#L27-L35)
- [TestHelper 集合比較](https://github.com/neavo/KeywordGacha/blob/140a402df844f0baa7b70ebc7495db4e20cdd559/module/TestHelper.py#L159-L175)

## 授權注意事項

在本次檢查的 commit tree 中沒有找到 `LICENSE` 檔案，README 並要求涉及商業行為或商業收益時先與作者聯絡。

因此，GalTransl 應參考設計概念並自行實作，不應未經授權直接複製 KeywordGacha 原始程式碼。

參考：[KeywordGacha 使用說明](https://github.com/neavo/KeywordGacha/blob/140a402df844f0baa7b70ebc7495db4e20cdd559/README.md#L23-L25)
