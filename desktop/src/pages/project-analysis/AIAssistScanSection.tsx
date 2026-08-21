import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Button } from '../../components/Button';
import { CustomSelect } from '../../components/CustomSelect';
import { Panel } from '../../components/Panel';
import { InlineFeedback } from '../../components/page-state';
import {
  fetchAIScanEnrichStatus,
  fetchAIScanResults,
  fetchAIScanStatus,
  fetchProjectFiles,
  getAIAssistProfilePayload,
  startAIScan,
  startAIScanEnrich,
  stopAIScan,
  stopAIScanEnrich,
  type AIAssistProfilePayload,
  type AIScanEnrichStatus,
  type AIScanMode,
  type AIScanResults,
  type AIScanStatus,
  type AIScanTerm,
} from '../../lib/api';
import { normalizeError } from '../../lib/errors';
import { t } from '../../lib/i18n';
import { AIAssistJobMonitor } from './AIAssistJobMonitor';

type AIAssistScanSectionProps = {
  projectId: string;
  configFileName: string;
};

export function AIAssistScanSection({ projectId, configFileName }: AIAssistScanSectionProps) {
  const navigate = useNavigate();
  const [status, setStatus] = useState<AIScanStatus | null>(null);
  const [results, setResults] = useState<AIScanResults | null>(null);
  const [mode, setMode] = useState<AIScanMode>('rating_vocab');
  const [busy, setBusy] = useState(false);
  const [inputFiles, setInputFiles] = useState<string[]>([]);
  const [selectedFile, setSelectedFile] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const previousStatusRef = useRef<string>('');
  const [selectedTerms, setSelectedTerms] = useState<Set<string>>(new Set());
  const [enrichStatus, setEnrichStatus] = useState<AIScanEnrichStatus | null>(null);
  const previousEnrichRef = useRef<string>('');

  const refreshStatus = useCallback(async () => {
    try {
      setStatus(await fetchAIScanStatus(projectId));
    } catch (err) {
      setError(normalizeError(err, t('載入文本掃描狀態失敗')));
    }
  }, [projectId]);

  const loadResults = useCallback(async () => {
    try {
      setResults(await fetchAIScanResults(projectId, configFileName));
    } catch (err) {
      setError(normalizeError(err, t('載入文本掃描結果失敗')));
    }
  }, [configFileName, projectId]);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    void Promise.all([
      refreshStatus(),
      loadResults(),
      fetchProjectFiles(projectId).then((response) => {
        if (cancelled) return;
        const files = response.input_files
          .filter((item) => item.is_file)
          .map((item) => item.name);
        setInputFiles(files);
        setSelectedFile((current) => (current && files.includes(current) ? current : (files[0] ?? '')));
      }),
    ]).catch((err) => {
      if (!cancelled) setError(normalizeError(err, t('載入來源檔案失敗')));
    });
    return () => { cancelled = true; };
  }, [loadResults, projectId, refreshStatus]);

  const running = status?.status === 'running' || status?.status === 'pending';

  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => { void refreshStatus(); }, 2000);
    return () => window.clearInterval(timer);
  }, [refreshStatus, running]);

  useEffect(() => {
    const current = status?.status ?? '';
    const previous = previousStatusRef.current;
    previousStatusRef.current = current;
    if (
      (previous === 'running' || previous === 'pending')
      && (current === 'completed' || current === 'stopped' || current === 'failed')
    ) {
      void loadResults();
    }
  }, [loadResults, status?.status]);

  const ratingStats = useMemo(() => {
    let restrictedLines = 0;
    let totalLines = 0;
    for (const table of Object.values(results?.ratings ?? {})) {
      for (const rating of Object.values(table)) {
        totalLines += 1;
        if (rating === 'R') restrictedLines += 1;
      }
    }
    return { restrictedLines, totalLines };
  }, [results]);

  const handleStart = useCallback(async (files?: string[]) => {
    setBusy(true);
    setError(null);
    setInfo(null);
    try {
      const payload: { config_file_name: string; files?: string[]; mode: AIScanMode } & AIAssistProfilePayload = {
        config_file_name: configFileName,
        mode,
        ...getAIAssistProfilePayload(projectId),
      };
      if (files?.length) payload.files = files;
      setStatus(await startAIScan(projectId, payload));
    } catch (err) {
      setError(normalizeError(err, t('文本掃描啟動失敗')));
    } finally {
      setBusy(false);
    }
  }, [configFileName, mode, projectId]);

  const handleStop = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      setStatus(await stopAIScan(projectId));
    } catch (err) {
      setError(normalizeError(err, t('停止文本掃描失敗')));
    } finally {
      setBusy(false);
    }
  }, [projectId]);

  const copyUnlistedTerms = async (items: AIScanTerm[]) => {
    const text = items.filter((item) => !item.in_dict).map((item) => item.term).join('\n');
    try {
      await navigator.clipboard.writeText(text);
      setInfo(t('已複製未入典語彙'));
      setError(null);
    } catch (err) {
      setError(normalizeError(err, t('複製語彙失敗')));
    }
  };

  // ── AI 入典：勾選候補 → provider 擬定譯法/備註 → 直接寫入專案字典 ──
  const enrichRunning = enrichStatus?.status === 'running' || enrichStatus?.status === 'pending';

  const refreshEnrichStatus = useCallback(async () => {
    try {
      setEnrichStatus(await fetchAIScanEnrichStatus(projectId));
    } catch {
      // 後端未啟動時靜默
    }
  }, [projectId]);

  useEffect(() => {
    if (!enrichRunning) return;
    const timer = window.setInterval(() => { void refreshEnrichStatus(); }, 2000);
    return () => window.clearInterval(timer);
  }, [enrichRunning, refreshEnrichStatus]);

  useEffect(() => {
    const current = enrichStatus?.status ?? '';
    const previous = previousEnrichRef.current;
    previousEnrichRef.current = current;
    if (
      (previous === 'running' || previous === 'pending')
      && (current === 'completed' || current === 'stopped' || current === 'failed')
    ) {
      if (current === 'completed') {
        const added = enrichStatus?.added_terms?.length ?? 0;
        const skipped = enrichStatus?.skipped_terms?.length ?? 0;
        setInfo(t('AI 入典完成：寫入 {0} 詞、跳過 {1} 詞；請到字典管理頁校閱', added, skipped));
      }
      setSelectedTerms(new Set());
      void loadResults();
    }
  }, [enrichStatus, loadResults]);

  const toggleTerm = (term: string) => {
    setSelectedTerms((current) => {
      const next = new Set(current);
      if (next.has(term)) next.delete(term);
      else next.add(term);
      return next;
    });
  };

  const selectAllUnlisted = (items: AIScanTerm[]) => {
    setSelectedTerms((current) => {
      const next = new Set(current);
      for (const item of items) {
        if (!item.in_dict) next.add(item.term);
      }
      return next;
    });
  };

  const handleEnrich = useCallback(async () => {
    if (selectedTerms.size === 0) return;
    setBusy(true);
    setError(null);
    setInfo(null);
    try {
      const typeByTerm = new Map<string, string>();
      for (const entity of results?.entities ?? []) {
        if (entity.type) typeByTerm.set(entity.term, entity.type);
      }
      const terms = Array.from(selectedTerms).map((term) => ({
        term,
        ...(typeByTerm.has(term) ? { type: typeByTerm.get(term) } : {}),
      }));
      setEnrichStatus(await startAIScanEnrich(projectId, {
        config_file_name: configFileName,
        terms,
        ...getAIAssistProfilePayload(projectId),
      }));
    } catch (err) {
      setError(normalizeError(err, t('AI 入典啟動失敗')));
    } finally {
      setBusy(false);
    }
  }, [configFileName, projectId, results, selectedTerms]);

  const handleEnrichStop = useCallback(async () => {
    try {
      setEnrichStatus(await stopAIScanEnrich(projectId));
    } catch (err) {
      setError(normalizeError(err, t('停止 AI 入典失敗')));
    }
  }, [projectId]);

  const openExample = (filename: string, index: number) => {
    const query = new URLSearchParams({ file: filename, index: String(index) });
    navigate(`/project/${projectId}/cache?${query.toString()}`);
  };

  const hasResults = Boolean(
    results
    && (results.terms.length > 0 || results.entities.length > 0 || ratingStats.totalLines > 0),
  );

  return (
    <Panel
      className="ai-scan-section"
      title={t('文本掃描')}
      description={t('用 AI Assist 後端逐窗掃描原文，建立分級表、語彙候補與實體詞候補。')}
      actions={(
        <div className="ai-scan-mode" role="group" aria-label={t('掃描模式')}>
          <button
            type="button"
            className={`ai-scan-mode__btn${mode === 'rating_vocab' ? ' ai-scan-mode__btn--active' : ''}`}
            onClick={() => setMode('rating_vocab')}
            disabled={running}
          >
            <span>{t('分級＋語彙')}</span>
            <small>{t('R/G、擬聲詞、俗語、口癖')}</small>
          </button>
          <button
            type="button"
            className={`ai-scan-mode__btn${mode === 'entity_terms' ? ' ai-scan-mode__btn--active' : ''}`}
            onClick={() => setMode('entity_terms')}
            disabled={running}
          >
            <span>{t('專名／實體詞')}</span>
            <small>{t('人名、地名、組織、特殊物品')}</small>
          </button>
        </div>
      )}
    >
      {error ? <InlineFeedback tone="error" title={t('操作失敗')} description={error} /> : null}
      {info ? <InlineFeedback tone="success" title={t('操作完成')} description={info} /> : null}

      <div className="ai-scan-controls">
        <div className="ai-scan-controls__all">
          <strong>{t('完整語料')}</strong>
          <span>{t('掃描 gt_input 內所有可載入的來源檔案。')}</span>
          <Button disabled={busy || running} onClick={() => void handleStart()}>
            {t('掃描全部')}
          </Button>
        </div>
        <div className="ai-scan-controls__file">
          <label>
            <strong>{t('指定來源檔')}</strong>
            <CustomSelect
              compact
              value={selectedFile}
              disabled={busy || running || inputFiles.length === 0}
              onChange={(event) => setSelectedFile(event.target.value)}
            >
              {inputFiles.length === 0 ? <option value="">{t('沒有可掃描的來源檔案')}</option> : null}
              {inputFiles.map((filename) => <option key={filename} value={filename}>{filename}</option>)}
            </CustomSelect>
          </label>
          <Button
            variant="secondary"
            disabled={busy || running || !selectedFile}
            onClick={() => void handleStart([selectedFile])}
          >
            {t('掃描指定檔案')}
          </Button>
        </div>
      </div>

      {status && status.status !== 'idle' ? (
        <AIAssistJobMonitor
          status={status}
          title={t('文本掃描進度')}
          stopBusy={busy}
          onStop={() => void handleStop()}
        />
      ) : null}

      {ratingStats.totalLines > 0 ? (
        <div className="ai-scan-summary">
          <span>{t('分級：R {0} 行 / 共 {1} 行', ratingStats.restrictedLines, ratingStats.totalLines)}</span>
          {results?.ratingsMeta.updated_at ? <span>{results.ratingsMeta.updated_at}</span> : null}
        </div>
      ) : null}

      {(results?.terms.length || results?.entities.length) ? (
        <div className="ai-scan-enrich-bar">
          <span>{t('已勾選 {0} 個候補', selectedTerms.size)}</span>
          <Button
            variant="primary"
            disabled={busy || enrichRunning || selectedTerms.size === 0}
            onClick={() => void handleEnrich()}
          >
            {enrichRunning ? t('入典中…') : t('AI 入典（{0}）', selectedTerms.size)}
          </Button>
          {selectedTerms.size > 0 ? (
            <button type="button" className="ai-scan-enrich-bar__clear" onClick={() => setSelectedTerms(new Set())}>
              {t('清除勾選')}
            </button>
          ) : null}
          <span className="ai-scan-enrich-bar__hint">
            {t('勾選候補後由 AI 擬定譯法與備註直接寫入專案字典；成品到字典管理頁維護')}
          </span>
        </div>
      ) : null}

      {enrichStatus && enrichStatus.status !== 'idle' ? (
        <AIAssistJobMonitor
          status={enrichStatus}
          title={t('AI 入典進度')}
          stopBusy={busy}
          onStop={() => void handleEnrichStop()}
        />
      ) : null}

      {results?.terms.length ? (
        <section className="ai-scan-results">
          <header>
            <h3>{t('語彙候補 ({0})', results.terms.length)}</h3>
            <button type="button" onClick={() => selectAllUnlisted(results.terms)}>{t('全選未入典')}</button>
            <button type="button" onClick={() => void copyUnlistedTerms(results.terms)}>{t('複製未入典')}</button>
          </header>
          <div className="ai-scan-terms">
            {results.terms.map((item) => {
              const example = item.examples[0];
              return (
                <div key={item.canonical || item.term} className="ai-scan-term">
                  <input
                    type="checkbox"
                    className="ai-scan-term__check"
                    disabled={item.in_dict || enrichRunning}
                    checked={selectedTerms.has(item.term)}
                    onChange={() => toggleTerm(item.term)}
                    aria-label={t('勾選 {0}', item.term)}
                  />
                  <button
                    type="button"
                    className="ai-scan-term__body"
                    disabled={!example}
                    onClick={() => { if (example) openExample(example.filename, example.index); }}
                    title={example ? t('跳转到 {0} #{1}', example.filename, example.index) : item.term}
                  >
                    <span className="ai-scan-term__text">{item.term}</span>
                    <span className="ai-scan-term__count">×{item.count}</span>
                    {item.in_dict ? <span className="ai-scan-term__dict">{t('已入典')}</span> : null}
                  </button>
                </div>
              );
            })}
          </div>
        </section>
      ) : null}

      {results?.entities.length ? (
        <section className="ai-scan-results">
          <header>
            <h3>{t('專名候補 ({0})', results.entities.length)}</h3>
            <button type="button" onClick={() => selectAllUnlisted(results.entities)}>{t('全選未入典')}</button>
            <button type="button" onClick={() => void copyUnlistedTerms(results.entities)}>{t('複製未入典')}</button>
          </header>
          <div className="ai-scan-terms">
            {results.entities.map((item) => {
              const example = item.examples[0];
              return (
                <div key={`entity-${item.canonical}`} className="ai-scan-term">
                  <input
                    type="checkbox"
                    className="ai-scan-term__check"
                    disabled={item.in_dict || enrichRunning}
                    checked={selectedTerms.has(item.term)}
                    onChange={() => toggleTerm(item.term)}
                    aria-label={t('勾選 {0}', item.term)}
                  />
                  <button
                    type="button"
                    className="ai-scan-term__body"
                    disabled={!example}
                    onClick={() => { if (example) openExample(example.filename, example.index); }}
                    title={example ? t('跳转到 {0} #{1}', example.filename, example.index) : item.term}
                  >
                    {item.type ? (
                      <span className={`ai-scan-term__type ai-scan-term__type--${item.type}`}>
                        {item.type === 'person' ? t('人') : item.type === 'location' ? t('地') : item.type === 'organization' ? t('組') : t('物')}
                      </span>
                    ) : null}
                    <span className="ai-scan-term__text">{item.term}</span>
                    <span className="ai-scan-term__count">×{item.count}</span>
                    {item.in_dict ? <span className="ai-scan-term__dict">{t('已入典')}</span> : null}
                  </button>
                </div>
              );
            })}
          </div>
        </section>
      ) : null}

      {!running && !hasResults ? (
        <div className="ai-scan-empty">{t('尚未掃描。需在配置的 AI Assist 區塊啟用並設定後端。')}</div>
      ) : null}
    </Panel>
  );
}
