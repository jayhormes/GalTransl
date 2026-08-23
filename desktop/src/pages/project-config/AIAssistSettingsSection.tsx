import { useState } from 'react';
import { Button } from '../../components/Button';
import { CustomSelect } from '../../components/CustomSelect';
import { Panel } from '../../components/Panel';
import { InlineFeedback } from '../../components/page-state';
import {
  fetchAIAssistStatus,
  getAIAssistProfile,
  getAIAssistProfilePayload,
  setAIAssistProfile,
  type AIAssistStatus,
} from '../../lib/api';
import { normalizeError } from '../../lib/errors';
import { t } from '../../lib/i18n';

interface AIAssistSettingsSectionProps {
  projectId: string;
  configFileName: string;
  config: Record<string, unknown>;
  backendProfileNames: string[];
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
  backendProfileNames,
  onChange,
  onDirty,
}: AIAssistSettingsSectionProps) {
  const repair = asObject(config.repair);
  const preprocess = asObject(config.preprocess);
  const analysis = asObject(config.analysis);
  const [assistProfile, setAssistProfileState] = useState(() => getAIAssistProfile(projectId));
  const [checking, setChecking] = useState(false);
  const [status, setStatus] = useState<AIAssistStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);

  const update = (patch: Record<string, unknown>) => {
    onChange({ ...config, ...patch });
    onDirty();
    setStatus(null);
    setStatusError(null);
  };

  const updateStage = (name: 'repair' | 'preprocess' | 'analysis', patch: Record<string, unknown>) => {
    const current = name === 'repair' ? repair : name === 'preprocess' ? preprocess : analysis;
    update({ [name]: { ...current, ...patch } });
  };

  const selectAssistProfile = (name: string) => {
    setAIAssistProfile(projectId, name);
    setAssistProfileState(name);
    setStatus(null);
    setStatusError(null);
  };

  const checkConnection = async () => {
    setChecking(true);
    setStatus(null);
    setStatusError(null);
    try {
      setStatus(await fetchAIAssistStatus(projectId, configFileName, getAIAssistProfilePayload(projectId)));
    } catch (error) {
      setStatusError(normalizeError(error, t('AI Assist 連線檢查失敗')));
    } finally {
      setChecking(false);
    }
  };

  return (
    <Panel
      title="AI Assist"
      description={t('獨立於主翻譯的譯前分析與問題修正；後端統一在「翻譯後端設定」頁維護，這裡只需選用。')}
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
          <span>{t('AI Assist 後端')}</span>
          <CustomSelect
            value={assistProfile}
            onChange={(event) => selectAssistProfile(event.target.value)}
          >
            <option value="">{t('依專案 YAML 設定（進階）')}</option>
            {backendProfileNames.map((name) => (
              <option key={name} value={name}>{name}</option>
            ))}
          </CustomSelect>
          <span className="field__hint">
            {assistProfile
              ? t('預分析、掃描與 AI 校對都以「{0}」執行；設定內容請至「翻譯後端設定」頁編輯。', assistProfile)
              : t('未選用 profile 時，後端由專案 YAML 的 aiAssist 區段決定；建議在「翻譯後端設定」頁建立 profile（支援 OpenAI 相容、Sakura 與 Codex App Server）後於此選用。')}
          </span>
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
            {checking ? t('檢查中…') : t('檢查後端連線')}
          </Button>
          <span className="field__hint" style={{ display: 'block', marginTop: 4 }}>
            {assistProfile
              ? t('目前選擇後端「{0}」，將以該端點進行檢查。', assistProfile)
              : t('將以專案 YAML 已儲存的 aiAssist 設定進行檢查。')}
          </span>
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
