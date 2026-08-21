import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ProjectPageContext } from '../components/ProjectLayout';
import { Button } from '../components/Button';
import { PageHeader } from '../components/PageHeader';
import { Panel } from '../components/Panel';
import { EmptyState, InlineFeedback, LoadingState } from '../components/page-state';
import {
  fetchAIArtifacts,
  fetchAIArtifactJobStatus,
  generateAIArtifact,
  publishAIArtifact,
  stopAIArtifactGeneration,
  getAIAssistProfile,
  setAIAssistProfile,
  getAIAssistProfilePayload,
  getBackendProfileNames,
  type AIArtifactDescriptor,
  type AIArtifactDraft,
  type AIArtifactJobStatus,
  type AIArtifactType,
} from '../lib/api';
import { CustomSelect } from '../components/CustomSelect';
import { normalizeError } from '../lib/errors';
import { t } from '../lib/i18n';
import { AIAssistScanSection } from './project-analysis/AIAssistScanSection';
import { AIAssistJobMonitor } from './project-analysis/AIAssistJobMonitor';

const ARTIFACT_ORDER: AIArtifactType[] = ['address', 'pov', 'route', 'dictionary'];

const ARTIFACT_DEFAULTS: Record<AIArtifactType, Omit<AIArtifactDescriptor, 'type'>> = {
  address: {
    label: '稱呼表',
    description: '從說話者、稱呼語與上下文草擬說話者→被稱呼者矩陣。',
    draft: null,
  },
  pov: {
    label: '視角表',
    description: '按劇本檔案草擬主要視角、性別與備註。',
    draft: null,
  },
  route: {
    label: '路線圖',
    description: '將劇本檔案分配到路線，並草擬每條路線摘要。',
    draft: null,
  },
  dictionary: {
    label: '字典池',
    description: '抽取專名與固定搭配，草擬譯前、GPT 或譯後字典候選。',
    draft: null,
  },
};

function defaultArtifacts(): AIArtifactDescriptor[] {
  return ARTIFACT_ORDER.map((type) => ({ type, ...ARTIFACT_DEFAULTS[type] }));
}

function initialEdits(draft: AIArtifactDraft | null): Record<string, string> {
  const result: Record<string, string> = {};
  for (const item of draft?.items ?? []) {
    result[item.id] = JSON.stringify(item.value, null, 2);
  }
  return result;
}

function initialSelection(draft: AIArtifactDraft | null): Set<string> {
  return new Set(
    (draft?.items ?? [])
      .filter((item) => item.status === 'pending' && item.validationErrors.length === 0)
      .map((item) => item.id),
  );
}

export function ProjectAnalysisPage({ ctx }: { ctx: ProjectPageContext }) {
  const { projectId, configFileName } = ctx;
  const [activeSection, setActiveSection] = useState<'analysis' | 'scan'>('analysis');
  const [assistProfile, setAssistProfileState] = useState<string>(() => getAIAssistProfile(projectId));
  const profileNames = useMemo(() => getBackendProfileNames(), []);
  const [artifacts, setArtifacts] = useState<AIArtifactDescriptor[]>(defaultArtifacts);
  const [analysisEnabled, setAnalysisEnabled] = useState(true);
  const [activeType, setActiveType] = useState<AIArtifactType>('address');
  const [loading, setLoading] = useState(true);
  const [generationBusy, setGenerationBusy] = useState(false);
  const [generationStatus, setGenerationStatus] = useState<AIArtifactJobStatus | null>(null);
  const previousGenerationStatusRef = useRef('');
  const [publishing, setPublishing] = useState(false);
  const [allowRestricted, setAllowRestricted] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);

  const active = useMemo(
    () => artifacts.find((item) => item.type === activeType) ?? null,
    [activeType, artifacts],
  );
  const draft = active?.draft ?? null;

  const applyDraft = useCallback((type: AIArtifactType, nextDraft: AIArtifactDraft) => {
    setArtifacts((current) => current.map((item) => (
      item.type === type ? { ...item, draft: nextDraft } : item
    )));
    setEdits(initialEdits(nextDraft));
    setSelected(initialSelection(nextDraft));
  }, []);

  const load = useCallback(async () => {
    if (!projectId) return;
    setLoading(true);
    setError(null);
    try {
      const result = await fetchAIArtifacts(projectId, configFileName);
      const returned = new Map(result.artifacts.map((item) => [item.type, item]));
      const ordered = ARTIFACT_ORDER.map((type) => returned.get(type) ?? { type, ...ARTIFACT_DEFAULTS[type] });
      setArtifacts(ordered);
      setAnalysisEnabled(result.enabled !== false);
      const current = ordered.find((item) => item.type === activeType)?.draft ?? null;
      setEdits(initialEdits(current));
      setSelected(initialSelection(current));
    } catch (err) {
      setArtifacts(defaultArtifacts());
      setAnalysisEnabled(false);
      setError(normalizeError(err, t('載入 AI 預分析草稿失敗')));
    } finally {
      setLoading(false);
    }
  }, [activeType, configFileName, projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  const refreshGenerationStatus = useCallback(async () => {
    try {
      setGenerationStatus(await fetchAIArtifactJobStatus(projectId));
    } catch (err) {
      setError(normalizeError(err, t('載入預分析進度失敗')));
    }
  }, [projectId]);

  useEffect(() => {
    void refreshGenerationStatus();
  }, [refreshGenerationStatus]);

  const generationRunning = generationStatus?.status === 'pending' || generationStatus?.status === 'running';

  useEffect(() => {
    if (!generationRunning) return;
    const timer = window.setInterval(() => { void refreshGenerationStatus(); }, 1500);
    return () => window.clearInterval(timer);
  }, [generationRunning, refreshGenerationStatus]);

  useEffect(() => {
    const current = generationStatus?.status ?? '';
    const previous = previousGenerationStatusRef.current;
    previousGenerationStatusRef.current = current;
    if (previous !== 'pending' && previous !== 'running') return;
    if (current === 'completed') {
      setInfo(t('AI 草稿已產生，發布前請逐項核對證據與內容。'));
      void load();
    } else if (current === 'stopped') {
      setInfo(t('預分析已停止，未完成草稿不會寫入。'));
    } else if (current === 'failed') {
      setError(generationStatus?.error || t('產生 AI 預分析草稿失敗'));
    }
  }, [generationStatus?.error, generationStatus?.status, load]);

  const switchArtifact = (type: AIArtifactType) => {
    setActiveType(type);
    const next = artifacts.find((item) => item.type === type)?.draft ?? null;
    setEdits(initialEdits(next));
    setSelected(initialSelection(next));
    setError(null);
    setInfo(null);
  };

  const handleGenerate = async () => {
    if (!projectId || generationBusy || generationRunning) return;
    setGenerationBusy(true);
    setError(null);
    setInfo(null);
    try {
      const started = await generateAIArtifact(projectId, {
        config_file_name: configFileName,
        artifact: activeType,
        allow_restricted: allowRestricted,
        ...getAIAssistProfilePayload(projectId),
      });
      setGenerationStatus(started);
      if (started.status === 'completed') {
        setInfo(t('AI 草稿已產生，發布前請逐項核對證據與內容。'));
        await load();
      }
    } catch (err) {
      setError(normalizeError(err, t('產生 AI 預分析草稿失敗')));
    } finally {
      setGenerationBusy(false);
    }
  };

  const handleStopGeneration = async () => {
    if (!generationRunning || generationBusy) return;
    setGenerationBusy(true);
    setError(null);
    try {
      setGenerationStatus(await stopAIArtifactGeneration(projectId));
    } catch (err) {
      setError(normalizeError(err, t('停止預分析失敗')));
    } finally {
      setGenerationBusy(false);
    }
  };

  const handlePublish = async () => {
    if (!projectId || !draft || publishing || generationRunning || selected.size === 0) return;
    const items: Array<{ id: string; value: Record<string, unknown> }> = [];
    try {
      for (const item of draft.items) {
        if (!selected.has(item.id)) continue;
        const parsed = JSON.parse(edits[item.id] ?? '{}');
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
          throw new Error(`${item.id}: value 必須是 JSON object`);
        }
        items.push({ id: item.id, value: parsed as Record<string, unknown> });
      }
    } catch (err) {
      setError(normalizeError(err, t('草稿 JSON 格式錯誤')));
      return;
    }
    setPublishing(true);
    setError(null);
    setInfo(null);
    try {
      const result = await publishAIArtifact(projectId, {
        config_file_name: configFileName,
        artifact: activeType,
        items,
      });
      if (result.draft) applyDraft(activeType, result.draft);
      setInfo(t('已發布 {0} 項；略過 {1} 項。輸出：{2}', result.published.length, result.skipped.length, result.files.join(', ') || '—'));
    } catch (err) {
      setError(normalizeError(err, t('發布 AI 預分析草稿失敗')));
    } finally {
      setPublishing(false);
    }
  };

  if (loading) return <LoadingState />;

  return (
    <div className="project-analysis-page">
      <PageHeader
        title="AI Assist"
        description={t('集中管理一次性的專案預分析，以及可重複執行的全文文本掃描。')}
      />

      <div className="project-assist-profile">
        <span className="project-assist-profile__label">{t('AI Assist 後端')}</span>
        <CustomSelect
          compact
          value={assistProfile}
          onChange={(event) => {
            const value = event.target.value;
            setAIAssistProfile(projectId, value);
            setAssistProfileState(value);
          }}
        >
          <option value="">{t('依 AI Assist 設定（Codex 等）')}</option>
          {profileNames.map((name) => (
            <option key={name} value={name}>{name}</option>
          ))}
        </CustomSelect>
        <span className="project-assist-profile__hint">
          {t('選翻譯後端 profile 即以該端點執行預分析／掃描／AI 校對；本地端點不受 R 級限制影響')}
        </span>
      </div>

      <div className="project-assist-sections" role="tablist" aria-label="AI Assist">
        <button
          type="button"
          role="tab"
          aria-selected={activeSection === 'analysis'}
          className={`project-assist-section${activeSection === 'analysis' ? ' project-assist-section--active' : ''}`}
          onClick={() => setActiveSection('analysis')}
        >
          <span>{t('專案預分析')}</span>
          <small>{t('稱呼、視角、路線與字典草稿')}</small>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeSection === 'scan'}
          className={`project-assist-section${activeSection === 'scan' ? ' project-assist-section--active' : ''}`}
          onClick={() => setActiveSection('scan')}
        >
          <span>{t('文本掃描')}</span>
          <small>{t('全文分級、語彙與專名候補')}</small>
        </button>
      </div>

      {activeSection === 'analysis' ? (
        <>
          {error ? <InlineFeedback tone="error" title={t('操作失敗')} description={error} /> : null}
          {info ? <InlineFeedback tone="success" title={t('操作完成')} description={info} /> : null}
          {!analysisEnabled ? (
            <InlineFeedback
              tone="info"
              title={t('AI Assist 尚未啟用')}
              description={t('四種預分析項目仍可檢視；產生草稿前請先到「配置編輯 → AI Assist」啟用並儲存設定。')}
            />
          ) : null}

          <div className="project-analysis-tabs">
            {artifacts.map((item) => (
              <button
                key={item.type}
                type="button"
                className={`project-analysis-tab${item.type === activeType ? ' project-analysis-tab--active' : ''}`}
                onClick={() => switchArtifact(item.type)}
              >
                <span>{item.label}</span>
                <small>{item.draft ? t('{0} 項草稿', item.draft.items.length) : t('尚未分析')}</small>
              </button>
            ))}
          </div>

          <Panel title={active?.label ?? activeType} description={active?.description ?? ''}>
            <div className="project-analysis-toolbar">
              <label className="project-analysis-restricted">
                <input
                  type="checkbox"
                  checked={allowRestricted}
                  onChange={(event) => setAllowRestricted(event.target.checked)}
                />
                <span>{t('本次明確放行 R 級內容')}</span>
              </label>
              <Button disabled={!analysisEnabled || generationBusy || generationRunning || publishing} onClick={() => void handleGenerate()}>
                {generationBusy || generationRunning ? t('分析中…') : draft ? t('重新產生草稿') : t('產生草稿')}
              </Button>
            </div>
            <p className="project-analysis-policy">
              {t('未放行時，命中本地 R 級規則的行不會送給 AI provider；放行還必須先在 AI Assist 設定中允許。')}
            </p>

            {generationStatus && generationStatus.status !== 'idle' ? (
              <AIAssistJobMonitor
                status={generationStatus}
                title={t('專案預分析進度')}
                stopBusy={generationBusy}
                onStop={() => void handleStopGeneration()}
              />
            ) : null}

            {!draft ? (
              <EmptyState title={t('尚無草稿')} description={t('按「產生草稿」從 gt_input 建立附證據的候選項目。')} />
            ) : (
              <>
                <div className="project-analysis-meta">
                  <span>{draft.provider} · {draft.model} · {draft.reasoningEffort}</span>
                  <span>{t('總行數 {0}；抽樣 {1}；R 級略過 {2}', draft.stats.totalLines, draft.stats.sampledLines, draft.stats.restrictedSkipped)}</span>
                  <span>{draft.createdAt}</span>
                </div>
                {draft.stats.loaderErrors.length > 0 ? (
                  <InlineFeedback
                    tone="info"
                    title={t('部分輸入檔無法載入')}
                    description={draft.stats.loaderErrors.map((item) => `${item.filename}: ${item.error}`).join('；')}
                  />
                ) : null}
                <div className="project-analysis-items">
                  {draft.items.map((item) => {
                    const selectable = item.status !== 'published' && item.evidence.length > 0;
                    return (
                      <article key={item.id} className={`project-analysis-item project-analysis-item--${item.status}`}>
                        <header>
                          <label>
                            <input
                              type="checkbox"
                              disabled={!selectable || publishing}
                              checked={selected.has(item.id)}
                              onChange={(event) => setSelected((current) => {
                                const next = new Set(current);
                                if (event.target.checked) next.add(item.id);
                                else next.delete(item.id);
                                return next;
                              })}
                            />
                            <strong>{item.status === 'published' ? t('已發布') : item.status === 'human_review' ? t('需要人工確認') : t('待核准')}</strong>
                          </label>
                          <span>{t('信心 {0}%', Math.round(item.confidence * 100))}</span>
                        </header>
                        <textarea
                          rows={Math.max(6, (edits[item.id] ?? '').split('\n').length + 1)}
                          value={edits[item.id] ?? ''}
                          disabled={publishing}
                          spellCheck={false}
                          onChange={(event) => setEdits((current) => ({ ...current, [item.id]: event.target.value }))}
                        />
                        <p className="project-analysis-item__reason">{item.reason}</p>
                        {item.validationErrors.length > 0 ? (
                          <p className="project-analysis-item__errors">{item.validationErrors.join('；')}</p>
                        ) : null}
                        <details>
                          <summary>{t('證據 {0} 筆', item.evidence.length)}</summary>
                          {item.evidence.map((evidence) => (
                            <blockquote key={`${evidence.filename}:${evidence.index}`}>
                              <strong>{evidence.filename} #{evidence.index}</strong>
                              <span>{evidence.text}</span>
                            </blockquote>
                          ))}
                        </details>
                      </article>
                    );
                  })}
                </div>
                <div className="project-analysis-publish">
                  <span>{t('已選 {0} / {1}', selected.size, draft.items.length)}</span>
                  <Button disabled={publishing || generationRunning || selected.size === 0} onClick={() => void handlePublish()}>
                    {publishing ? t('發布中…') : t('發布選取項目')}
                  </Button>
                </div>
              </>
            )}
          </Panel>
        </>
      ) : (
        <AIAssistScanSection projectId={projectId} configFileName={configFileName} />
      )}
    </div>
  );
}
