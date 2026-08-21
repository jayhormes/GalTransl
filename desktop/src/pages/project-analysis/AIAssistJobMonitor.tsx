import { useEffect, useMemo, useRef, useState } from 'react';
import { Button } from '../../components/Button';
import type { AIAssistJobStatus } from '../../lib/api';
import { t } from '../../lib/i18n';

type AIAssistJobMonitorProps = {
  status: AIAssistJobStatus;
  title?: string;
  stopBusy?: boolean;
  onStop?: () => void;
};

function formatDuration(secondsValue: number | null | undefined): string {
  if (secondsValue == null || !Number.isFinite(secondsValue)) return '—';
  const seconds = Math.max(0, Math.round(secondsValue));
  if (seconds < 60) return t('{0} 秒', seconds);
  const minutes = Math.floor(seconds / 60);
  const remainder = seconds % 60;
  if (minutes < 60) return t('{0} 分 {1} 秒', minutes, remainder);
  const hours = Math.floor(minutes / 60);
  return t('{0} 小時 {1} 分', hours, minutes % 60);
}

function statusLabel(status: AIAssistJobStatus['status']): string {
  if (status === 'pending') return t('等待中');
  if (status === 'running') return t('執行中');
  if (status === 'completed') return t('已完成');
  if (status === 'stopped') return t('已停止');
  if (status === 'failed') return t('失敗');
  return t('閒置');
}

export function AIAssistJobMonitor({
  status,
  title = t('工作進度'),
  stopBusy = false,
  onStop,
}: AIAssistJobMonitorProps) {
  const running = status.status === 'pending' || status.status === 'running';
  const [clock, setClock] = useState(0);
  const logRef = useRef<HTMLDivElement | null>(null);
  const logs = status.logs ?? [];

  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => setClock((value) => value + 1), 1000);
    return () => window.clearInterval(timer);
  }, [running]);

  useEffect(() => {
    if (!logRef.current) return;
    logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [logs.length]);

  const elapsedSeconds = useMemo(() => {
    if (running && status.started_at) {
      const started = Date.parse(status.started_at);
      if (Number.isFinite(started)) return Math.max(0, (Date.now() - started) / 1000);
    }
    return status.elapsed_seconds ?? 0;
  }, [clock, running, status.elapsed_seconds, status.started_at]);

  const total = status.total_units ?? 0;
  const completed = status.completed_units ?? 0;
  const progress = Math.max(
    0,
    Math.min(100, status.progress_percent ?? (total > 0 ? (completed / total) * 100 : 0)),
  );
  const speed = status.units_per_minute ?? 0;
  const unit = status.unit_label || t('項');
  const estimatedFinish = useMemo(() => {
    if (!running || status.eta_seconds == null || status.eta_seconds < 0) return '—';
    return new Date(Date.now() + status.eta_seconds * 1000).toLocaleTimeString([], {
      hour: '2-digit',
      minute: '2-digit',
    });
  }, [clock, running, status.eta_seconds]);

  return (
    <section className={`ai-job-monitor ai-job-monitor--${status.status}`} aria-live="polite">
      <header className="ai-job-monitor__header">
        <div>
          <span className="ai-job-monitor__eyebrow">{title}</span>
          <strong>{status.stage || statusLabel(status.status)}</strong>
          {status.current_item ? <small title={status.current_item}>{status.current_item}</small> : null}
        </div>
        <div className="ai-job-monitor__header-actions">
          <span className={`ai-job-monitor__state ai-job-monitor__state--${status.status}`}>
            {statusLabel(status.status)}
          </span>
          {running && onStop ? (
            <Button variant="secondary" disabled={stopBusy || status.stop_requested} onClick={onStop}>
              {status.stop_requested ? t('停止中…') : t('停止')}
            </Button>
          ) : null}
        </div>
      </header>

      <div className="ai-job-monitor__progress" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(progress)}>
        <div style={{ width: `${progress}%` }} />
      </div>
      <div className="ai-job-monitor__progress-meta">
        <span>{total > 0 ? `${completed} / ${total} ${unit}` : statusLabel(status.status)}</span>
        <strong>{Math.round(progress)}%</strong>
      </div>

      <div className="ai-job-monitor__metrics">
        <div><span>{t('運作時間')}</span><strong>{formatDuration(elapsedSeconds)}</strong></div>
        <div><span>{t('處理速度')}</span><strong>{speed > 0 ? `${speed.toFixed(speed < 10 ? 1 : 0)} ${unit}/${t('分鐘')}` : '—'}</strong></div>
        <div><span>{t('預估完成')}</span><strong title={formatDuration(status.eta_seconds)}>{estimatedFinish}</strong></div>
        <div><span>{t('模型')}</span><strong title={[status.provider, status.model].filter(Boolean).join(' · ')}>{[status.provider, status.model].filter(Boolean).join(' · ') || '—'}</strong></div>
      </div>

      {status.error ? <div className="ai-job-monitor__error">{status.error}</div> : null}

      <details className="ai-job-monitor__logs" open={running || status.status === 'failed'}>
        <summary>{t('執行 Log')} <span>{logs.length}</span></summary>
        <div ref={logRef} className="ai-job-monitor__log-list">
          {logs.length > 0 ? logs.map((entry, index) => (
            <div key={`${entry.ts}:${index}`} className={`ai-job-monitor__log ai-job-monitor__log--${entry.level}`}>
              <time>{entry.ts ? new Date(entry.ts).toLocaleTimeString() : '—'}</time>
              <span>{entry.message}</span>
            </div>
          )) : <div className="ai-job-monitor__log-empty">{t('尚無 Log')}</div>}
        </div>
      </details>
    </section>
  );
}
