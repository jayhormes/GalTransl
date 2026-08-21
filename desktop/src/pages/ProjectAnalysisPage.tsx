import { useCallback, useEffect, useMemo, useState } from 'react';
import type { ProjectPageContext } from '../components/ProjectLayout';
import { Button } from '../components/Button';
import { PageHeader } from '../components/PageHeader';
import { Panel } from '../components/Panel';
import { EmptyState, InlineFeedback, LoadingState } from '../components/page-state';
import {
  fetchAIArtifacts,
  generateAIArtifact,
  publishAIArtifact,
  type AIArtifactDescriptor,
  type AIArtifactDraft,
  type AIArtifactType,
} from '../lib/api';
import { normalizeError } from '../lib/errors';
import { t } from '../lib/i18n';

const ARTIFACT_ORDER: AIArtifactType[] = ['address', 'pov', 'route', 'dictionary'];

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
  const [artifacts, setArtifacts] = useState<AIArtifactDescriptor[]>([]);
  const [activeType, setActiveType] = useState<AIArtifactType>('address');
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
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
      const ordered = [...result.artifacts].sort(
        (a, b) => ARTIFACT_ORDER.indexOf(a.type) - ARTIFACT_ORDER.indexOf(b.type),
      );
      setArtifacts(ordered);
      const current = ordered.find((item) => item.type === activeType)?.draft ?? null;
      setEdits(initialEdits(current));
      setSelected(initialSelection(current));
    } catch (err) {
      setError(normalizeError(err, t('載入 AI 預分析草稿失敗')));
    } finally {
      setLoading(false);
    }
  }, [activeType, configFileName, projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  const switchArtifact = (type: AIArtifactType) => {
    setActiveType(type);
    const next = artifacts.find((item) => item.type === type)?.draft ?? null;
    setEdits(initialEdits(next));
    setSelected(initialSelection(next));
    setError(null);
    setInfo(null);
  };

  const handleGenerate = async () => {
    if (!projectId || generating) return;
    setGenerating(true);
    setError(null);
    setInfo(null);
    try {
      const generated = await generateAIArtifact(projectId, {
        config_file_name: configFileName,
        artifact: activeType,
        allow_restricted: allowRestricted,
      });
      applyDraft(activeType, generated);
      setInfo(t('AI 草稿已產生，發布前請逐項核對證據與內容。'));
    } catch (err) {
      setError(normalizeError(err, t('產生 AI 預分析草稿失敗')));
    } finally {
      setGenerating(false);
    }
  };

  const handlePublish = async () => {
    if (!projectId || !draft || publishing || selected.size === 0) return;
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
        title={t('AI 專案預分析')}
        description={t('一次性草擬稱呼表、視角表、路線圖與字典池；AI 只建立草稿，勾選發布後才寫入正式檔案。')}
      />
      {error ? <InlineFeedback tone="error" title={t('操作失敗')} description={error} /> : null}
      {info ? <InlineFeedback tone="success" title={t('操作完成')} description={info} /> : null}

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
          <Button disabled={generating || publishing} onClick={() => void handleGenerate()}>
            {generating ? t('分析中…') : draft ? t('重新產生草稿') : t('產生草稿')}
          </Button>
        </div>
        <p className="project-analysis-policy">
          {t('未放行時，命中本地 R 級規則的行不會送給 AI provider；放行還必須先在 AI Assist 設定中允許。')}
        </p>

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
              <Button disabled={publishing || selected.size === 0} onClick={() => void handlePublish()}>
                {publishing ? t('發布中…') : t('發布選取項目')}
              </Button>
            </div>
          </>
        )}
      </Panel>
    </div>
  );
}
