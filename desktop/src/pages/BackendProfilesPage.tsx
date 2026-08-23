import { useCallback, useEffect, useState } from 'react';
import { BackendConfigEditor } from '../components/BackendConfigEditor';
import { Button } from '../components/Button';
import { PageHeader } from '../components/PageHeader';
import { Panel } from '../components/Panel';
import { EmptyState, InlineFeedback, LoadingState } from '../components/page-state';
import { ProxyConfigEditor } from '../components/ProxyConfigEditor';
import {
  createBackendProfile,
  deleteBackendProfile,
  fetchBackendProfiles,
  getDefaultBackendProfile,
  setDefaultBackendProfile,
  testBackendProfile,
  type BackendProfileTestResult } from '../lib/api';
import { normalizeError } from '../lib/errors';
import { t } from '../lib/i18n';

type ProfileEntry = {
  name: string;
  config: Record<string, unknown>;
};

const DEFAULT_BACKEND_CONFIG: Record<string, unknown> = {};
const MISSING_PROFILE_META = '—';

function getRecord(value: unknown): Record<string, unknown> | null {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return null;
  return value as Record<string, unknown>;
}

function getFirstArrayRecord(value: unknown): Record<string, unknown> | null {
  if (!Array.isArray(value) || value.length === 0) return null;
  return getRecord(value[0]);
}

function getFirstArrayString(value: unknown): string | null {
  if (!Array.isArray(value) || value.length === 0) return null;
  return getNonEmptyString(value[0]);
}

function getNonEmptyString(value: unknown): string | null {
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  return trimmed ? trimmed : null;
}

function TestResultLine({ result }: { result: BackendProfileTestResult }) {
  const tone = !result.ok ? 'error' : result.available ? 'success' : 'info';
  const text = !result.ok
    ? t('{0}：连接失败——{1}', result.backend, result.error || t('未知错误'))
    : result.available
      ? t('{0}：连接成功，模型 {1} 可用', result.backend, result.model || '')
      : t('{0}：连接成功，但模型「{1}」不在端点回报的模型清单中', result.backend, result.model || '');
  return <div className={`profile-test-line profile-test-line--${tone}`}>{text}</div>;
}

function TestResultList({ results }: { results: BackendProfileTestResult[] }) {
  if (results.length === 0) {
    return <div className="profile-test-line profile-test-line--info">{t('配置为空，没有可测试的后端段')}</div>;
  }
  return (
    <>
      {results.map((result, idx) => <TestResultLine key={`${result.backend}-${idx}`} result={result} />)}
    </>
  );
}

function getProfileMeta(config: Record<string, unknown>) {
  const openAiCompatible = getRecord(config['OpenAI-Compatible']);
  const firstOpenAiToken = getFirstArrayRecord(openAiCompatible?.tokens);
  const sakuraLlm = getRecord(config.SakuraLLM);
  const firstSakuraEndpoint = getFirstArrayString(sakuraLlm?.endpoints);
  const appServer = getRecord(config.AppServer);
  const appServerCommand = getNonEmptyString(appServer?.command);

  const baseUrl =
    getNonEmptyString(firstOpenAiToken?.endpoint) ??
    firstSakuraEndpoint ??
    (appServerCommand ? `app-server · ${appServerCommand}` : null) ??
    MISSING_PROFILE_META;

  const modelName =
    getNonEmptyString(firstOpenAiToken?.modelName) ??
    getNonEmptyString(sakuraLlm?.rewriteModelName) ??
    getNonEmptyString(appServer?.model) ??
    MISSING_PROFILE_META;

  return { baseUrl, modelName };
}


export function BackendProfilesPage() {
  const [profiles, setProfiles] = useState<ProfileEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [defaultProfile, setDefaultProfileState] = useState(getDefaultBackendProfile());

  // Editor state
  const [editingName, setEditingName] = useState('');
  const [editingConfig, setEditingConfig] = useState<Record<string, unknown>>(DEFAULT_BACKEND_CONFIG);
  const [isEditing, setIsEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);

  // New-profile dialog state
  const [showNewDialog, setShowNewDialog] = useState(false);
  const [newProfileName, setNewProfileName] = useState('');
  const [creating, setCreating] = useState(false);

  // Connection test state
  const [cardTestResults, setCardTestResults] = useState<Record<string, BackendProfileTestResult[]>>({});
  const [testingName, setTestingName] = useState<string | null>(null);
  const [dialogTesting, setDialogTesting] = useState(false);
  const [dialogTestResults, setDialogTestResults] = useState<BackendProfileTestResult[] | null>(null);

  const handleTestCard = useCallback(async (entry: ProfileEntry) => {
    setTestingName(entry.name);
    try {
      const { results } = await testBackendProfile(entry.config);
      setCardTestResults((prev) => ({ ...prev, [entry.name]: results }));
    } catch (err) {
      setCardTestResults((prev) => ({
        ...prev,
        [entry.name]: [{ backend: '—', ok: false, available: false, error: normalizeError(err, t('测试失败')) }],
      }));
    } finally {
      setTestingName(null);
    }
  }, []);

  const handleTestDialog = useCallback(async () => {
    setDialogTesting(true);
    setDialogTestResults(null);
    try {
      const { results } = await testBackendProfile(editingConfig);
      setDialogTestResults(results);
    } catch (err) {
      setDialogTestResults([
        { backend: '—', ok: false, available: false, error: normalizeError(err, t('测试失败')) },
      ]);
    } finally {
      setDialogTesting(false);
    }
  }, [editingConfig]);

  const loadProfiles = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchBackendProfiles();
      const entries: ProfileEntry[] = Object.entries(data.profiles || {}).map(
        ([name, config]) => ({ name, config: config as Record<string, unknown> })
      );
      setProfiles(entries);
    } catch (err) {
      setError(normalizeError(err, t('加载后端配置失败')));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadProfiles();
  }, [loadProfiles]);

  const openNewDialog = useCallback(() => {
    setNewProfileName('');
    setShowNewDialog(true);
    setError(null);
    setSaveSuccess(false);
  }, []);

  const closeNewDialog = useCallback(() => {
    if (creating) return;
    setShowNewDialog(false);
    setNewProfileName('');
  }, [creating]);

  const handleCreate = useCallback(async () => {
    const name = newProfileName.trim();
    if (!name) {
      setError(t('配置名称不能为空'));
      return;
    }
    if (profiles.some((p) => p.name === name)) {
      setError(t('配置「{0}」已存在', name));
      return;
    }
    setCreating(true);
    setError(null);
    try {
      const newConfig = JSON.parse(JSON.stringify(DEFAULT_BACKEND_CONFIG));
      await createBackendProfile(name, newConfig);
      setSaveSuccess(true);
      setShowNewDialog(false);
      setNewProfileName('');
      await loadProfiles();
      // Immediately open the edit dialog for the new profile
      setEditingName(name);
      setEditingConfig(newConfig);
      setIsEditing(true);
    } catch (err) {
      setError(normalizeError(err, t('创建配置失败')));
    } finally {
      setCreating(false);
    }
  }, [newProfileName, profiles, loadProfiles]);

  const handleEdit = useCallback((entry: ProfileEntry) => {
    setIsEditing(true);
    setEditingName(entry.name);
    setEditingConfig(JSON.parse(JSON.stringify(entry.config)));
    setSaveSuccess(false);
    setError(null);
    setDialogTestResults(null);
  }, []);

  const handleCancel = useCallback(() => {
    setIsEditing(false);
    setEditingName('');
    setEditingConfig(DEFAULT_BACKEND_CONFIG);
    setSaveSuccess(false);
    setError(null);
    setDialogTestResults(null);
  }, []);

  const handleSave = useCallback(async () => {
    const name = editingName.trim();
    if (!name) {
      setError(t('配置名称不能为空'));
      return;
    }
    setSaving(true);
    setError(null);
    setSaveSuccess(false);
    try {
      await createBackendProfile(name, editingConfig);
      setSaveSuccess(true);
      setIsEditing(false);
      setDialogTestResults(null);
      setCardTestResults((prev) => {
        const next = { ...prev };
        delete next[name];
        return next;
      });
      void loadProfiles();
    } catch (err) {
      setError(normalizeError(err, t('保存配置失败')));
    } finally {
      setSaving(false);
    }
  }, [editingName, editingConfig, loadProfiles]);

  const handleDelete = useCallback(async (name: string) => {
    if (!confirm(t('确定要删除配置「{0}」吗？', name))) return;
    try {
      await deleteBackendProfile(name);
      // If we're editing this profile, close the editor
      if (editingName === name) {
        handleCancel();
      }
      void loadProfiles();
    } catch (err) {
      setError(normalizeError(err, t('删除配置失败')));
    }
  }, [editingName, handleCancel, loadProfiles]);

  return (
    <div className="backend-profiles-page">
      <PageHeader
        className="backend-profiles-page__header"
        title={t('🤖 翻译后端配置')}
        description={t('管理全局后端配置，翻译与 AI Assist 均可在项目中直接选用，避免每个项目都重复配置。')}
        status={
          <>
            {error && <InlineFeedback tone="error" title={t('操作失败')} description={error} />}
            {saveSuccess && <InlineFeedback className="inline-alert--floating" tone="success" title={t('配置已保存')} description={t('新的后端配置已写入，可在项目中直接选用。')} onDismiss={() => setSaveSuccess(false)} />}
          </>
        }
      />

      <div className="backend-profiles-page__content">
        <Panel
          className="backend-profiles-page__list-panel"
          title={t('配置列表')}
          description={t('已创建的全局翻译后端配置。')}
          actions={(
            <Button onClick={openNewDialog}>
              {t('+ 新建配置')}
            </Button>
          )}
        >
          {loading ? (
            <LoadingState title={t('加载配置列表中…')} description={t('正在读取全局翻译后端配置。')} />
          ) : profiles.length === 0 ? (
            <EmptyState
              title={t('暂无配置')}
              description={t('点击右上角「新建配置」按钮创建一个翻译后端配置。')}
            />
          ) : (
            <div className="profile-list">
              {profiles.map((entry) => {
                const { baseUrl, modelName } = getProfileMeta(entry.config);

                return (
                  <div key={entry.name} className="profile-card">
                    <div className="profile-card__info">
                      <div className="profile-card__name">
                        {entry.name}
                        {defaultProfile === entry.name && (
                          <span className="profile-card__badge">{t('默认')}</span>
                        )}
                      </div>
                      <div className="profile-card__meta">{t('Base URL：{0}', baseUrl)}</div>
                      <div className="profile-card__meta">{t('模型：{0}', modelName)}</div>
                      {cardTestResults[entry.name] && (
                        <div className="profile-card__test-results">
                          <TestResultList results={cardTestResults[entry.name]} />
                        </div>
                      )}
                    </div>
                    <div className="profile-card__actions">
                      <Button
                        variant="secondary"
                        onClick={() => void handleTestCard(entry)}
                        disabled={testingName !== null}
                      >
                        {testingName === entry.name ? t('测试中…') : t('测试连接')}
                      </Button>
                      {defaultProfile !== entry.name ? (
                        <Button
                          variant="secondary"
                          onClick={() => {
                            setDefaultBackendProfile(entry.name);
                            setDefaultProfileState(entry.name);
                          }}
                        >
                          {t('设为默认')}
                        </Button>
                      ) : (
                        <Button
                          variant="secondary"
                          onClick={() => {
                            setDefaultBackendProfile('');
                            setDefaultProfileState('');
                          }}
                        >
                          {t('取消默认')}
                        </Button>
                      )}
                      <Button
                        variant="secondary"
                        onClick={() => handleEdit(entry)}
                      >
                        {t('编辑')}
                      </Button>
                      <Button
                        variant="secondary"
                        onClick={() => void handleDelete(entry.name)}
                      >
                        {t('删除')}
                      </Button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </Panel>

      </div>

      {isEditing && (
        <div
          className="backend-profiles-page__dialog-overlay"
          role="dialog"
          aria-modal="true"
          aria-labelledby="edit-profile-dialog-title"
        >
          <div
            className="backend-profiles-page__dialog backend-profiles-page__dialog--wide"
            onClick={(e) => e.stopPropagation()}
          >
            <header className="backend-profiles-page__dialog-header">
              <h3
                id="edit-profile-dialog-title"
                className="backend-profiles-page__dialog-title"
              >
                {t('编辑配置 - {0}', editingName)}
              </h3>
              <p className="backend-profiles-page__dialog-subtitle">
                {t('配置翻译后端参数，与项目配置中的翻译后端设置一致。')}
              </p>
            </header>

            <div className="backend-profiles-page__dialog-body">
              <div className="config-form">
                <BackendConfigEditor
                  config={editingConfig}
                  onChange={setEditingConfig}
                  allowAppServer
                />

                <ProxyConfigEditor
                  proxyConfig={(editingConfig.proxy as Record<string, unknown>) || {}}
                  onChange={(newProxy) => {
                    setEditingConfig((prev) => ({ ...prev, proxy: newProxy }));
                    setSaveSuccess(false);
                  }}
                />
              </div>
              {dialogTestResults && (
                <div className="profile-card__test-results">
                  <TestResultList results={dialogTestResults} />
                </div>
              )}
              {error && <InlineFeedback tone="error" description={error} />}
            </div>

            <div className="form-actions">
              <Button
                variant="secondary"
                onClick={() => void handleTestDialog()}
                disabled={dialogTesting || saving}
              >
                {dialogTesting ? t('测试中…') : t('测试连接')}
              </Button>
              <Button variant="secondary" onClick={handleCancel} disabled={saving}>
                {t('取消')}
              </Button>
              <Button
                onClick={() => void handleSave()}
                disabled={saving || !editingName.trim()}
              >
                {saving ? t('保存中…') : t('保存配置')}
              </Button>
            </div>
          </div>
        </div>
      )}

      {showNewDialog && (
        <div
          className="backend-profiles-page__dialog-overlay"
          role="dialog"
          aria-modal="true"
          aria-labelledby="new-profile-dialog-title"
          onClick={closeNewDialog}
        >
          <div
            className="backend-profiles-page__dialog"
            onClick={(e) => e.stopPropagation()}
          >
            <h3
              id="new-profile-dialog-title"
              className="backend-profiles-page__dialog-title"
            >
              {t('新建后端配置')}
            </h3>
            <label className="field">
              <span>{t('配置名称')}</span>
              <input
                type="text"
                value={newProfileName}
                onChange={(e) => setNewProfileName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') { e.preventDefault(); void handleCreate(); }
                  else if (e.key === 'Escape') { e.preventDefault(); closeNewDialog(); }
                }}
                placeholder={t('例如：gpt5')}
                autoFocus
                disabled={creating}
              />
              <span className="field__hint">{t('配置名称创建后不可修改，可在列表中点击「编辑」填写具体参数。')}</span>
            </label>
            {error && <InlineFeedback tone="error" description={error} />}
            <div className="form-actions">
              <Button
                onClick={() => void handleCreate()}
                disabled={creating || !newProfileName.trim()}
              >
                {creating ? t('创建中…') : t('创建')}
              </Button>
              <Button variant="secondary" onClick={closeNewDialog} disabled={creating}>
                {t('取消')}
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
