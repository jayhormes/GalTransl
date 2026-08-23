import { useCallback, useEffect, useRef, useState } from 'react';
import { CustomSelect } from './CustomSelect';
import { fetchOpenAIModels } from '../lib/api';
import { t as tr } from '../lib/i18n';

type TokenEntry = {
  token: string;
  endpoint: string;
  modelName: string;
  stream?: boolean;
};

type BackendConfigEditorProps = {
  config: Record<string, unknown>;
  onChange: (newConfig: Record<string, unknown>) => void;
  readOnly?: boolean;
  /** Optional proxy config (e.g., project-level proxy) to use when fetching the model list. */
  proxy?: { http?: string; https?: string } | null;
  /** 顯示「AI Assist · App Server」類型（僅翻譯後端設定頁；翻譯本身不支援此協定）。 */
  allowAppServer?: boolean;
};

export function BackendConfigEditor({ config, onChange, readOnly = false, proxy = null, allowAppServer = false }: BackendConfigEditorProps) {
  const hasOai = 'OpenAI-Compatible' in config;
  const hasSakura = 'SakuraLLM' in config;
  const hasAppServer = 'AppServer' in config;

  const oaiConfig = (config?.['OpenAI-Compatible'] || {}) as Record<string, unknown>;
  const sakuraConfig = (config?.['SakuraLLM'] || {}) as Record<string, unknown>;
  const appServerConfig = (config?.AppServer || {}) as Record<string, unknown>;

  const tokens = (Array.isArray(oaiConfig.tokens) ? oaiConfig.tokens : []) as TokenEntry[];

  // Toggle backend type presence
  const toggleBackendType = useCallback((type: 'OpenAI-Compatible' | 'SakuraLLM' | 'AppServer', enabled: boolean) => {
    if (readOnly) return;
    if (enabled) {
      if (type === 'OpenAI-Compatible') {
        onChange({
          ...config,
          'OpenAI-Compatible': {
            tokens: [],
            tokenStrategy: 'random',
            checkAvailable: true,
            globalRequestRPM: 0,
            apiTimeout: 300,
            apiErrorWait: 'auto',
          },
        });
      } else if (type === 'AppServer') {
        onChange({
          ...config,
          AppServer: {
            command: 'codex',
            args: ['app-server'],
            model: 'gpt-5.6-luna',
            reasoningEffort: 'max',
            validateModel: true,
          },
        });
      } else {
        onChange({
          ...config,
          SakuraLLM: {
            endpoints: [],
            rewriteModelName: '',
          },
        });
      }
    } else {
      const next = { ...config };
      delete next[type];
      onChange(next);
    }
  }, [config, onChange, readOnly]);

  // Update a single key in AppServer section
  const updateAppServer = useCallback((key: string, value: unknown) => {
    if (readOnly) return;
    onChange({ ...config, AppServer: { ...appServerConfig, [key]: value } });
  }, [config, appServerConfig, onChange, readOnly]);

  // Update a single key in OpenAI-Compatible section
  const updateOai = useCallback((key: string, value: unknown) => {
    if (readOnly) return;
    onChange({ ...config, 'OpenAI-Compatible': { ...oaiConfig, [key]: value } });
  }, [config, oaiConfig, onChange, readOnly]);

  // Update a single key in SakuraLLM section
  const updateSakura = useCallback((key: string, value: unknown) => {
    if (readOnly) return;
    onChange({ ...config, SakuraLLM: { ...sakuraConfig, [key]: value } });
  }, [config, sakuraConfig, onChange, readOnly]);

  const sakuraEndpoints = (Array.isArray(sakuraConfig.endpoints)
    ? sakuraConfig.endpoints
    : [String(sakuraConfig.endpoints ?? sakuraConfig.endpoint ?? '')]) as string[];

  const updateSakuraEndpoint = useCallback((index: number, val: string) => {
    if (readOnly) return;
    const next = [...sakuraEndpoints];
    next[index] = val;
    updateSakura('endpoints', next);
  }, [sakuraEndpoints, updateSakura, readOnly]);

  const addSakuraEndpoint = useCallback(() => {
    if (readOnly) return;
    const next = [...sakuraEndpoints, ''];
    updateSakura('endpoints', next);
  }, [sakuraEndpoints, updateSakura, readOnly]);

  const removeSakuraEndpoint = useCallback((index: number) => {
    if (readOnly) return;
    const next = sakuraEndpoints.filter((_, i) => i !== index);
    updateSakura('endpoints', next);
  }, [sakuraEndpoints, updateSakura, readOnly]);

  // Tokens list operations
  const addToken = useCallback(() => {
    if (readOnly) return;
    const next = [...tokens, { token: '', endpoint: '', modelName: '' }];
    updateOai('tokens', next);
  }, [tokens, updateOai, readOnly]);

  const removeToken = useCallback((index: number) => {
    if (readOnly) return;
    const next = tokens.filter((_, i) => i !== index);
    updateOai('tokens', next);
  }, [tokens, updateOai, readOnly]);

  const updateToken = useCallback((index: number, field: keyof TokenEntry, value: string | boolean) => {
    if (readOnly) return;
    const next = tokens.map((t, i) => i === index ? { ...t, [field]: value } : t);
    updateOai('tokens', next);
  }, [tokens, updateOai, readOnly]);

  // Per-token model-list fetch state
  type ModelsState = { loading: boolean; error: string | null; models: string[] };
  const [modelsState, setModelsState] = useState<Record<number, ModelsState>>({});
  // Which token's model dropdown is currently open (null = none)
  const [openDropdownIdx, setOpenDropdownIdx] = useState<number | null>(null);
  const dropdownContainerRef = useRef<HTMLDivElement | null>(null);

  // Close dropdown on outside click
  useEffect(() => {
    if (openDropdownIdx == null) return;
    const handler = (e: MouseEvent) => {
      if (dropdownContainerRef.current && !dropdownContainerRef.current.contains(e.target as Node)) {
        setOpenDropdownIdx(null);
      }
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [openDropdownIdx]);

  const handleFetchModels = useCallback(async (index: number) => {
    const entry = tokens[index];
    if (!entry) return;
    setModelsState((prev) => ({
      ...prev,
      [index]: { loading: true, error: null, models: prev[index]?.models ?? [] },
    }));
    try {
      const res = await fetchOpenAIModels({
        endpoint: entry.endpoint || '',
        token: entry.token || '',
        proxy: proxy && (proxy.http || proxy.https) ? proxy : null,
      });
      setModelsState((prev) => ({
        ...prev,
        [index]: { loading: false, error: null, models: res.models || [] },
      }));
      if ((res.models?.length ?? 0) > 0) {
        setOpenDropdownIdx(index);
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : tr('请求失败');
      setModelsState((prev) => ({
        ...prev,
        [index]: { loading: false, error: msg, models: prev[index]?.models ?? [] },
      }));
    }
  }, [tokens, proxy]);

  return (
    <>
      {/* Backend type selector */}
      <label className="field">
        <span>{tr('后端类型')}</span>
        <div className="backend-type-toggle">
          <label className="toggle-checkbox">
            <input
              type="checkbox"
              disabled={readOnly}
              checked={hasOai}
              onChange={(e) => toggleBackendType('OpenAI-Compatible', e.target.checked)}
            />
            <span>{tr('OpenAI 兼容接口')}</span>
          </label>
          <label className="toggle-checkbox">
            <input
              type="checkbox"
              disabled={readOnly}
              checked={hasSakura}
              onChange={(e) => toggleBackendType('SakuraLLM', e.target.checked)}
            />
            <span>{tr('Sakura 本地模型')}</span>
          </label>
          {(allowAppServer || hasAppServer) && (
            <label className="toggle-checkbox">
              <input
                type="checkbox"
                disabled={readOnly}
                checked={hasAppServer}
                onChange={(e) => toggleBackendType('AppServer', e.target.checked)}
              />
              <span>{tr('App Server（Codex，仅 AI Assist）')}</span>
            </label>
          )}
        </div>
        <span className="field__hint">
          {tr('可复选：翻译时由项目选用的翻译引擎决定读取哪一段（GPT 引擎读 OpenAI 兼容、Sakura 引擎读 Sakura 段）；AI Assist 按 App Server → OpenAI 兼容 → Sakura 的顺序取用。单一后端只勾一项即可。')}
        </span>
        {(allowAppServer || hasAppServer) && (
          <span className="field__hint">{tr('App Server 是 JSONL/stdio 协定，仅供 AI Assist 使用；翻译任务会忽略此类型。')}</span>
        )}
      </label>

      {/* OpenAI-Compatible section */}
      {hasOai && (
        <>
          <h3 className="config-section-title">{tr('OpenAI 兼容接口')}</h3>

          {/* Tokens list */}
          <div className="token-list">
            <div className="token-list__header">
              <span className="token-list__title">{tr('API 令牌列表')}</span>
              {!readOnly && (
                <button type="button" className="token-list__add-btn" onClick={addToken}>
                  {tr('+ 添加令牌')}
                </button>
              )}
            </div>

            {tokens.length === 0 && (
              <div className="token-list__empty">
                {tr('暂无令牌，请点击「添加令牌」按钮添加。')}
              </div>
            )}

            {tokens.map((t, idx) => {
              const ms = modelsState[idx];
              return (
              <div key={idx} className="token-entry">
                <div className="token-entry__header">
                  <span className="token-entry__index">{tr('令牌 #{0}', idx + 1)}</span>
                  {!readOnly && (
                    <button
                      type="button"
                      className="token-entry__remove-btn"
                      onClick={() => removeToken(idx)}
                      title={tr('删除此令牌')}
                    >
                      ✕
                    </button>
                  )}
                </div>
                <label className="field field--inline">
                  <span>API Key</span>
                  <input
                    type="text"
                    disabled={readOnly}
                    value={t.token ?? ''}
                    onChange={(e) => updateToken(idx, 'token', e.target.value)}
                    placeholder="sk-..."
                  />
                </label>
                <label className="field field--inline">
                  <span>Base URL</span>
                  <input
                    type="text"
                    disabled={readOnly}
                    value={t.endpoint ?? ''}
                    onChange={(e) => updateToken(idx, 'endpoint', e.target.value)}
                    placeholder="http://127.0.0.1:8080"
                  />
                </label>
                <label className="field field--inline">
                  <span>{tr('模型名称')}</span>
                  <div className="model-name-row">
                    <div
                      className={`model-name-combo${openDropdownIdx === idx ? ' model-name-combo--open' : ''}`}
                      ref={openDropdownIdx === idx ? dropdownContainerRef : undefined}
                    >
                      <input
                        type="text"
                        disabled={readOnly}
                        value={t.modelName ?? ''}
                        onChange={(e) => updateToken(idx, 'modelName', e.target.value)}
                        placeholder="gpt-4o-mini"
                        className="model-name-combo__input"
                        onFocus={() => {
                          if (ms && ms.models.length > 0) setOpenDropdownIdx(idx);
                        }}
                      />
                      {ms && ms.models.length > 0 && (
                        <button
                          type="button"
                          className="model-name-combo__arrow"
                          onClick={() => setOpenDropdownIdx((cur) => (cur === idx ? null : idx))}
                          aria-label={tr('展开模型列表')}
                          aria-expanded={openDropdownIdx === idx}
                          tabIndex={-1}
                        >
                          <svg width="12" height="8" viewBox="0 0 12 8" fill="none" aria-hidden="true">
                            <path d="M1.5 1.5L6 6l4.5-4.5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
                          </svg>
                        </button>
                      )}
                      {openDropdownIdx === idx && ms && ms.models.length > 0 && (
                        <div className="custom-select__panel model-name-combo__panel" role="listbox">
                          {ms.models.map((m) => (
                            <div
                              key={m}
                              role="option"
                              aria-selected={t.modelName === m}
                              className={`custom-select__option${t.modelName === m ? ' custom-select__option--selected' : ''}`}
                              onMouseDown={(e) => {
                                e.preventDefault();
                                e.stopPropagation();
                                updateToken(idx, 'modelName', m);
                                setOpenDropdownIdx(null);
                              }}
                            >
                              {m}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                    {!readOnly && (
                      <button
                        type="button"
                        className="model-name-row__fetch-btn"
                        onClick={() => handleFetchModels(idx)}
                        disabled={modelsState[idx]?.loading}
                        title={tr('通过当前 API Key 和 Base URL 获取模型列表')}
                      >
                        {modelsState[idx]?.loading ? tr('获取中…') : tr('拉取模型列表')}
                      </button>
                    )}
                  </div>
                  {ms?.error && (
                    <span className="field__hint field__hint--error">
                      {tr('获取失败：{0}', ms.error)}
                    </span>
                  )}
                  {ms && !ms.error && ms.models.length > 0 && (
                    <span className="field__hint">
                      {tr('已获取 {0} 个模型，点击输入框右侧箭头可展开选择', ms.models.length)}
                    </span>
                  )}
                </label>
                <label className="field field--inline">
                  <span>{tr('流式请求')}</span>
                  <CustomSelect
                    disabled={readOnly}
                    value={t.stream == null ? '' : String(t.stream)}
                    onChange={(e) => {
                      if (e.target.value === '') updateToken(idx, 'stream', undefined as unknown as boolean);
                      else updateToken(idx, 'stream', e.target.value === 'true');
                    }}
                  >
                    <option value="">{tr('默认')}</option>
                    <option value="true">{tr('是')}</option>
                    <option value="false">{tr('否')}</option>
                  </CustomSelect>
                </label>
              </div>
              );
            })}
          </div>

          <label className="field">
            <span>{tr('令牌策略')}</span>
            <CustomSelect
              disabled={readOnly}
              value={String(oaiConfig.tokenStrategy ?? 'random')}
              onChange={(e) => updateOai('tokenStrategy', e.target.value)}
            >
              <option value="random">{tr('随机轮询')}</option>
              <option value="fallback">{tr('优先降级')}</option>
            </CustomSelect>
            <span className="field__hint">{tr('random 随机轮询；fallback 优先第一个，出错时使用下一个')}</span>
          </label>
          <label className="field">
            <span>{tr('测试模型可用性')}</span>
            <CustomSelect
              disabled={readOnly}
              value={String(oaiConfig.checkAvailable ?? 'true')}
              onChange={(e) => updateOai('checkAvailable', e.target.value === 'true')}
            >
              <option value="true">{tr('是')}</option>
              <option value="false">{tr('否')}</option>
            </CustomSelect>
          </label>
          <label className="field">
            <span>{tr('请求超时(秒)')}</span>
            <input
              disabled={readOnly}
              type="number"
              value={String(oaiConfig.apiTimeout ?? 300)}
              onChange={(e) => updateOai('apiTimeout', Number(e.target.value))}
            />
          </label>
          <label className="field">
            <span>{tr('全局请求限速(RPM)')}</span>
            <input
              disabled={readOnly}
              type="number"
              min={0}
              value={String(oaiConfig.globalRequestRPM ?? 0)}
              onChange={(e) => updateOai('globalRequestRPM', Number(e.target.value))}
            />
            <span className="field__hint">{tr('0 表示不限制；该限制在多任务间全局共享')}</span>
          </label>
          <label className="field">
            <span>{tr('API错误等待')}</span>
            <input
              disabled={readOnly}
              type="text"
              value={String(oaiConfig.apiErrorWait ?? 'auto')}
              onChange={(e) => updateOai('apiErrorWait', e.target.value)}
            />
            <span className="field__hint">{tr('auto 或 0-120秒')}</span>
          </label>
        </>
      )}

      {/* SakuraLLM section */}
      {hasSakura && (
        <>
          <h3 className="config-section-title" style={{ marginTop: hasOai ? '24px' : undefined }}>{tr('Sakura 本地模型')}</h3>
          
          <div className="token-list">
            <div className="token-list__header">
              <span className="token-list__title">{tr('端点列表')}</span>
              {!readOnly && (
                <button type="button" className="token-list__add-btn" onClick={addSakuraEndpoint}>
                  {tr('+ 添加端点')}
                </button>
              )}
            </div>

            {sakuraEndpoints.length === 0 && (
              <div className="token-list__empty">
                {tr('暂无端点，请点击「添加端点」按钮添加。')}
              </div>
            )}

            {sakuraEndpoints.map((ep, idx) => (
              <div key={idx} className="token-entry" style={{ marginBottom: '12px' }}>
                <div className="token-entry__header">
                  <span className="token-entry__index">{tr('端点 #{0}', idx + 1)}</span>
                  {!readOnly && (
                    <button
                      type="button"
                      className="token-entry__remove-btn"
                      onClick={() => removeSakuraEndpoint(idx)}
                      title={tr('删除此端点')}
                    >
                      ✕
                    </button>
                  )}
                </div>
                <label className="field field--inline">
                  <span>{tr('端点地址')}</span>
                  <input
                    type="text"
                    disabled={readOnly}
                    value={ep}
                    onChange={(e) => updateSakuraEndpoint(idx, e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        addSakuraEndpoint();
                      }
                    }}
                    placeholder="http://127.0.0.1:8501"
                  />
                </label>
              </div>
            ))}
          </div>

          <label className="field" style={{ marginTop: '12px' }}>
            <span>{tr('自定义模型名称')}</span>
            <input
              disabled={readOnly}
              type="text"
              value={String(sakuraConfig.rewriteModelName ?? '')}
              onChange={(e) => updateSakura('rewriteModelName', e.target.value)}
            />
            <span className="field__hint">{tr('使用 ollama 时需修改此项')}</span>
          </label>
        </>
      )}

      {/* AppServer section (AI Assist only) */}
      {hasAppServer && (
        <>
          <h3 className="config-section-title" style={{ marginTop: (hasOai || hasSakura) ? '24px' : undefined }}>
            {tr('App Server（Codex，仅 AI Assist）')}
          </h3>
          <label className="field">
            <span>{tr('启动指令')}</span>
            <input
              disabled={readOnly}
              type="text"
              value={String(appServerConfig.command ?? '')}
              onChange={(e) => updateAppServer('command', e.target.value)}
              placeholder="codex"
            />
            <span className="field__hint">{tr('可替换成其他兼容 JSONL/stdio 协定的工具')}</span>
          </label>
          <label className="field">
            <span>{tr('启动参数')}</span>
            <textarea
              disabled={readOnly}
              rows={3}
              value={(Array.isArray(appServerConfig.args) ? appServerConfig.args : []).map(String).join('\n')}
              onChange={(e) => updateAppServer('args', e.target.value.split('\n').map((v) => v.trim()).filter(Boolean))}
              placeholder={'app-server'}
            />
            <span className="field__hint">{tr('每行一个参数，不经 shell 展开。')}</span>
          </label>
          <label className="field">
            <span>{tr('模型名称')}</span>
            <input
              disabled={readOnly}
              type="text"
              value={String(appServerConfig.model ?? '')}
              onChange={(e) => updateAppServer('model', e.target.value)}
              placeholder="gpt-5.6-luna"
            />
          </label>
          <label className="field">
            <span>Reasoning effort</span>
            <input
              disabled={readOnly}
              type="text"
              value={String(appServerConfig.reasoningEffort ?? '')}
              onChange={(e) => updateAppServer('reasoningEffort', e.target.value)}
              placeholder="max"
            />
          </label>
          <label className="field toggle-checkbox">
            <input
              type="checkbox"
              disabled={readOnly}
              checked={appServerConfig.validateModel !== false}
              onChange={(e) => updateAppServer('validateModel', e.target.checked)}
            />
            <span>{tr('调用前以 model/list 验证模型与 reasoning effort')}</span>
          </label>
        </>
      )}
    </>
  );
}
