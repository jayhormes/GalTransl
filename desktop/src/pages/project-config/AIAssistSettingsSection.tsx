import { useState } from 'react';
import { Button } from '../../components/Button';
import { CustomSelect } from '../../components/CustomSelect';
import { Panel } from '../../components/Panel';
import { InlineFeedback } from '../../components/page-state';
import { fetchAIAssistStatus, type AIAssistStatus } from '../../lib/api';
import { normalizeError } from '../../lib/errors';
import { t } from '../../lib/i18n';

interface AIAssistSettingsSectionProps {
  projectId: string;
  configFileName: string;
  config: Record<string, unknown>;
  onChange: (value: Record<string, unknown>) => void;
  onDirty: () => void;
}

function asObject(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {};
}

function asStringList(value: unknown): string[] {
  return Array.isArray(value) ? value.map(String) : [];
}

export function AIAssistSettingsSection({
  projectId,
  configFileName,
  config,
  onChange,
  onDirty,
}: AIAssistSettingsSectionProps) {
  const provider = String(config.provider || 'app-server');
  const providerOptions = asObject(config.providerOptions);
  const appServer = asObject(providerOptions['app-server']);
  const openAI = asObject(providerOptions['openai-compatible']);
  const repair = asObject(config.repair);
  const preprocess = asObject(config.preprocess);
  const analysis = asObject(config.analysis);
  const [checking, setChecking] = useState(false);
  const [status, setStatus] = useState<AIAssistStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);

  const update = (patch: Record<string, unknown>) => {
    onChange({ ...config, ...patch });
    onDirty();
    setStatus(null);
    setStatusError(null);
  };

  const updateProviderOptions = (name: string, patch: Record<string, unknown>) => {
    update({
      providerOptions: {
        ...providerOptions,
        [name]: { ...asObject(providerOptions[name]), ...patch },
      },
    });
  };

  const updateStage = (name: 'repair' | 'preprocess' | 'analysis', patch: Record<string, unknown>) => {
    const current = name === 'repair' ? repair : name === 'preprocess' ? preprocess : analysis;
    update({ [name]: { ...current, ...patch } });
  };

  const checkConnection = async () => {
    setChecking(true);
    setStatus(null);
    setStatusError(null);
    try {
      setStatus(await fetchAIAssistStatus(projectId, configFileName));
    } catch (error) {
      setStatusError(normalizeError(error, t('AI Assist 連線檢查失敗')));
    } finally {
      setChecking(false);
    }
  };

  return (
    <Panel
      title="AI Assist"
      description={t('獨立於主翻譯後端的譯前分析與問題修正；可更換 provider、模型與執行端點。')}
    >
      <div className="config-form">
        <label className="field">
          <span>{t('啟用 AI Assist')}</span>
          <CustomSelect
            value={String(config.enabled === true)}
            onChange={(event) => update({ enabled: event.target.value === 'true' })}
          >
            <option value="true">{t('開啟')}</option>
            <option value="false">{t('關閉')}</option>
          </CustomSelect>
        </label>

        <label className="field">
          <span>{t('Provider 協定')}</span>
          <CustomSelect
            value={provider}
            onChange={(event) => update({ provider: event.target.value })}
          >
            <option value="app-server">App Server · JSONL/stdio</option>
            <option value="openai-compatible">OpenAI Compatible · HTTP</option>
          </CustomSelect>
          <span className="field__hint">
            {t('App Server 的 command 可替換成其他相容工具；不相容協定可新增 provider adapter。')}
          </span>
        </label>

        <label className="field">
          <span>{t('模型')}</span>
          <input
            value={String(config.model || '')}
            onChange={(event) => update({ model: event.target.value })}
            placeholder="gpt-5.6-luna"
          />
          <span className="field__hint">{t('可直接改成帳號或自訂端點提供的更高階模型。')}</span>
        </label>

        <label className="field">
          <span>{t('Reasoning effort')}</span>
          <input
            value={String(config.reasoningEffort || '')}
            onChange={(event) => update({ reasoningEffort: event.target.value })}
            placeholder="max"
          />
        </label>

        <label className="field">
          <span>{t('逾時秒數')}</span>
          <input
            type="number"
            min={1}
            value={Number(config.timeoutSeconds || 600)}
            onChange={(event) => update({ timeoutSeconds: Number(event.target.value) })}
          />
        </label>

        {provider === 'app-server' && (
          <>
            <label className="field">
              <span>{t('App Server 指令')}</span>
              <input
                value={String(appServer.command || '')}
                onChange={(event) => updateProviderOptions('app-server', { command: event.target.value })}
                placeholder="codex"
              />
            </label>
            <label className="field">
              <span>{t('啟動參數')}</span>
              <textarea
                rows={3}
                value={asStringList(appServer.args).join('\n')}
                onChange={(event) => updateProviderOptions('app-server', {
                  args: event.target.value.split('\n').map((value) => value.trim()).filter(Boolean),
                })}
                placeholder={'app-server\n--experimental'}
              />
              <span className="field__hint">{t('每行一個參數，不經 shell 展開。')}</span>
            </label>
            <label className="field">
              <span>{t('傳輸')}</span>
              <CustomSelect value="stdio" disabled>
                <option value="stdio">stdio · JSONL</option>
              </CustomSelect>
            </label>
            <label className="field config-toggle-row">
              <input
                type="checkbox"
                checked={appServer.validateModel !== false}
                onChange={(event) => updateProviderOptions('app-server', { validateModel: event.target.checked })}
              />
              <span>{t('呼叫前以 model/list 驗證模型與 reasoning effort')}</span>
            </label>
          </>
        )}

        {provider === 'openai-compatible' && (
          <>
            <label className="field">
              <span>{t('API Endpoint')}</span>
              <input
                value={String(openAI.endpoint || '')}
                onChange={(event) => updateProviderOptions('openai-compatible', { endpoint: event.target.value })}
                placeholder="https://api.openai.com/v1"
              />
            </label>
            <label className="field">
              <span>{t('API Key')}</span>
              <input
                type="password"
                autoComplete="off"
                value={String(openAI.apiKey || '')}
                onChange={(event) => updateProviderOptions('openai-compatible', { apiKey: event.target.value })}
              />
            </label>
            <label className="field config-toggle-row">
              <input
                type="checkbox"
                checked={openAI.responseFormat !== false}
                onChange={(event) => updateProviderOptions('openai-compatible', { responseFormat: event.target.checked })}
              />
              <span>{t('使用 JSON Schema response_format')}</span>
            </label>
            <label className="field config-toggle-row">
              <input
                type="checkbox"
                checked={openAI.sendReasoningEffort !== false}
                onChange={(event) => updateProviderOptions('openai-compatible', { sendReasoningEffort: event.target.checked })}
              />
              <span>{t('傳送 reasoning_effort 參數')}</span>
            </label>
          </>
        )}

        <div className="config-field-group">
          <div className="config-field-group__title">{t('問題修正')}</div>
          <div className="config-field-group__fields">
            <label className="field">
              <span>{t('每批句數')}</span>
              <input type="number" min={1} max={50} value={Number(repair.batchSize || 12)} onChange={(event) => updateStage('repair', { batchSize: Number(event.target.value) })} />
            </label>
            <label className="field">
              <span>{t('前後文句數')}</span>
              <input type="number" min={0} max={8} value={Number(repair.contextLines ?? 2)} onChange={(event) => updateStage('repair', { contextLines: Number(event.target.value) })} />
            </label>
            <label className="field">
              <span>{t('單次上限')}</span>
              <input type="number" min={1} value={Number(repair.maxItems || 50)} onChange={(event) => updateStage('repair', { maxItems: Number(event.target.value) })} />
            </label>
          </div>
        </div>

        <div className="config-field-group">
          <div className="config-field-group__title">{t('譯前分析')}</div>
          <div className="config-field-group__fields">
            <label className="field">
              <span>{t('每批句數')}</span>
              <input type="number" min={1} max={50} value={Number(preprocess.batchSize || 12)} onChange={(event) => updateStage('preprocess', { batchSize: Number(event.target.value) })} />
            </label>
            <label className="field">
              <span>{t('前後文句數')}</span>
              <input type="number" min={0} max={8} value={Number(preprocess.contextLines ?? 2)} onChange={(event) => updateStage('preprocess', { contextLines: Number(event.target.value) })} />
            </label>
            <label className="field">
              <span>{t('單次上限')}</span>
              <input type="number" min={1} value={Number(preprocess.maxItems || 50)} onChange={(event) => updateStage('preprocess', { maxItems: Number(event.target.value) })} />
            </label>
            <label className="field config-toggle-row">
              <input
                type="checkbox"
                checked={preprocess.autoEnablePlugin !== false}
                onChange={(event) => updateStage('preprocess', { autoEnablePlugin: event.target.checked })}
              />
              <span>{t('套用譯前提案時自動啟用 override plugin')}</span>
            </label>
          </div>
        </div>

        <div className="config-field-group">
          <div className="config-field-group__title">{t('專案預分析')}</div>
          <div className="config-field-group__fields">
            <label className="field">
              <span>{t('抽樣行數上限')}</span>
              <input type="number" min={1} value={Number(analysis.maxLines || 800)} onChange={(event) => updateStage('analysis', { maxLines: Number(event.target.value) })} />
            </label>
            <label className="field">
              <span>{t('送出字元上限')}</span>
              <input type="number" min={1000} value={Number(analysis.maxChars || 80000)} onChange={(event) => updateStage('analysis', { maxChars: Number(event.target.value) })} />
            </label>
            <label className="field">
              <span>{t('候選項目上限')}</span>
              <input type="number" min={1} value={Number(analysis.maxItems || 100)} onChange={(event) => updateStage('analysis', { maxItems: Number(event.target.value) })} />
            </label>
            <label className="field">
              <span>{t('每項證據上限')}</span>
              <input type="number" min={1} max={10} value={Number(analysis.evidencePerItem || 3)} onChange={(event) => updateStage('analysis', { evidencePerItem: Number(event.target.value) })} />
            </label>
            <label className="field config-toggle-row">
              <input
                type="checkbox"
                checked={analysis.allowRestricted === true}
                onChange={(event) => updateStage('analysis', { allowRestricted: event.target.checked })}
              />
              <span>{t('允許人工放行本地規則判定的 R 級內容')}</span>
            </label>
            <label className="field">
              <span>{t('追加 R 級本地 regex')}</span>
              <textarea
                rows={4}
                value={asStringList(analysis.restrictedPatterns).join('\n')}
                onChange={(event) => updateStage('analysis', {
                  restrictedPatterns: event.target.value.split('\n').map((value) => value.trim()).filter(Boolean),
                })}
                placeholder={'pattern-one\npattern-two'}
              />
              <span className="field__hint">{t('每行一條；未勾選放行時，命中內容不會送給 AI provider。')}</span>
            </label>
          </div>
        </div>

        <div>
          <Button variant="secondary" disabled={checking} onClick={() => void checkConnection()}>
            {checking ? t('檢查中…') : t('檢查已儲存設定的連線')}
          </Button>
        </div>
        {status && (
          <InlineFeedback
            tone={status.available ? 'success' : 'info'}
            title={status.available ? t('AI Assist 可用') : t('指定模型不可用')}
            description={`${status.provider} · ${status.model} · ${status.reasoningEffort}${status.supportedReasoningEfforts?.length ? ` · ${status.supportedReasoningEfforts.join(', ')}` : ''}`}
          />
        )}
        {statusError && <InlineFeedback tone="error" title={t('連線檢查失敗')} description={statusError} />}
      </div>
    </Panel>
  );
}
