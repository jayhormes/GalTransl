import { useCallback, useEffect, useRef, useState } from 'react';
import { Button } from './Button';
import {
  fetchAIDictRefineStatus,
  getAIAssistProfilePayload,
  startAIDictRefine,
  stopAIDictRefine,
  type AIDictRefineField,
  type AIDictRefineStatus,
} from '../lib/api';
import { normalizeError } from '../lib/errors';
import { t } from '../lib/i18n';

type AIDictRefineControlProps = {
  projectId: string;
  configFileName: string;
  fileKey: string;
  onDone: () => void;
  onError: (message: string) => void;
};

/** 字典管理頁的「AI 補充」：對選定字典檔的詞條，用當前 AI Assist 後端補備註（可選同時修譯文）。 */
export function AIDictRefineControl({ projectId, configFileName, fileKey, onDone, onError }: AIDictRefineControlProps) {
  const [fields, setFields] = useState<Set<AIDictRefineField>>(new Set(['note']));
  const [status, setStatus] = useState<AIDictRefineStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const previousRef = useRef<string>('');

  const running = status?.status === 'running' || status?.status === 'pending';

  const refresh = useCallback(async () => {
    try {
      setStatus(await fetchAIDictRefineStatus(projectId));
    } catch {
      // 後端未啟動時靜默
    }
  }, [projectId]);

  useEffect(() => { void refresh(); }, [refresh]);

  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => { void refresh(); }, 2000);
    return () => window.clearInterval(timer);
  }, [refresh, running]);

  useEffect(() => {
    const current = status?.status ?? '';
    const previous = previousRef.current;
    previousRef.current = current;
    if (
      (previous === 'running' || previous === 'pending')
      && (current === 'completed' || current === 'stopped' || current === 'failed')
    ) {
      onDone();
    }
  }, [onDone, status?.status]);

  const toggleField = (field: AIDictRefineField) => {
    setFields((current) => {
      const next = new Set(current);
      if (next.has(field)) next.delete(field);
      else next.add(field);
      return next;
    });
  };

  const handleStart = async () => {
    if (fields.size === 0) return;
    setBusy(true);
    try {
      setStatus(await startAIDictRefine(projectId, {
        config_file_name: configFileName,
        file: fileKey,
        fields: Array.from(fields),
        ...getAIAssistProfilePayload(projectId),
      }));
    } catch (err) {
      onError(normalizeError(err, t('AI 補充啟動失敗')));
    } finally {
      setBusy(false);
    }
  };

  const handleStop = async () => {
    try {
      setStatus(await stopAIDictRefine(projectId));
    } catch (err) {
      onError(normalizeError(err, t('停止 AI 補充失敗')));
    }
  };

  return (
    <div className="dict-ai-refine" title={t('用 AI Assist 當前後端補充本檔詞條；先到 AI Assist 頁選好後端 profile')}>
      <label className="dict-ai-refine__field">
        <input type="checkbox" checked={fields.has('note')} disabled={running} onChange={() => toggleField('note')} />
        {t('備註')}
      </label>
      <label className="dict-ai-refine__field">
        <input type="checkbox" checked={fields.has('target')} disabled={running} onChange={() => toggleField('target')} />
        {t('譯文')}
      </label>
      {running ? (
        <>
          <span className="dict-ai-refine__status">
            {status?.stage || t('入典中…')}（{status?.completed_units ?? 0}/{status?.total_units ?? 0}）
          </span>
          <Button variant="secondary" onClick={() => void handleStop()}>{t('停止')}</Button>
        </>
      ) : (
        <Button variant="secondary" disabled={busy || fields.size === 0} onClick={() => void handleStart()}>
          {t('AI 補充')}
        </Button>
      )}
    </div>
  );
}
