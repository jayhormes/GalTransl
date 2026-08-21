import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { createPortal } from 'react-dom';
import { invoke } from '@tauri-apps/api/core';
import { Button } from '../components/Button';
import { CustomSelect } from '../components/CustomSelect';
import { PageHeader } from '../components/PageHeader';
import type { ProjectPageContext } from '../components/ProjectLayout';
import { Panel } from '../components/Panel';
import { EmptyState, InlineFeedback, LoadingState } from '../components/page-state';
import { speakerStyle, speakerHue } from '../lib/speaker';
import { useNameDict, resolveSpeakerName } from '../lib/useNameDict';
import {
  CACHE_BROWSER_FONT_SIZE_CHANGE_EVENT,
  type FileEntry,
  type CacheEntry,
  type CacheSearchResult,
  type CacheSearchField,
  type CacheReplaceField,
  type CacheReplaceFileDetail,
  type ProblemEntry,
  type AIAssistMode,
  type AIAssistProposal,
  type AIAssistReviewResponse,
  type AIScanStatus,
  type AIScanResults,
  type AIScanMode,
  fetchAIScanStatus,
  fetchAIScanResults,
  startAIScan,
  stopAIScan,
  fetchProjectCache,
  fetchCacheFile,
  saveCacheFile,
  deleteCacheFiles,
  searchCache,
  replaceCache,
  fetchProjectProblems,
  reviewWithAIAssist,
  applyAIAssistProposals,
  fetchProjectConfig,
  getCacheBrowserFontSizePreference,
  updateProjectConfig } from '../lib/api';
import { normalizeError } from '../lib/errors';
import { t } from '../lib/i18n';

/** 兼容读取缓存字段：优先新key，回退旧key */
function src(e: CacheEntry): string { return e.post_src || e.post_jp || ''; }
/** 有效译文：校对版优先（与后端重建输出时的取值一致），回退初译 */
function dst(e: CacheEntry): string { return e.proofread_dst || e.proofread_zh || e.pre_dst || e.pre_zh || ''; }
/** 折叠态编辑的写入目标：已有校对版时改校对版，否则改初译（避免改了 pre_dst 却被校对版覆盖） */
function dstEditField(e: CacheEntry): keyof CacheEntry { return (e.proofread_dst || e.proofread_zh) ? 'proofread_dst' : 'pre_dst'; }
function escapeControlChars(text: string): string {
  return text.replace(/\r/g, '\\r').replace(/\n/g, '\\n');
}
function unescapeControlChars(text: string): string {
  return text.replace(/\\r/g, '\r').replace(/\\n/g, '\n');
}

type SidebarTab = 'files' | 'search' | 'problems' | 'scan';

/** 掃描結果的檔名以來源檔為準，快取檔一律 .json；比對一律去副檔名 */
function fileStem(name: string): string {
  return name.replace(/\.[^.]+$/, '');
}
type CacheContextMenuState = {
  x: number;
  y: number;
  filenames: string[];
  showDelete: boolean;
};
const MIN_REFRESH_SPIN_MS = 420;
const REFRESH_SPIN_CYCLE_MS = 500;

/* ── Highlight helper ── */
function HighlightText({ text, query }: { text: string; query: string }) {
  if (!query) return <>{text}</>;
  const lower = text.toLowerCase();
  const qLower = query.toLowerCase();
  const parts: React.ReactNode[] = [];
  let lastIdx = 0;
  let searchFrom = 0;
  while (searchFrom < lower.length) {
    const found = lower.indexOf(qLower, searchFrom);
    if (found === -1) break;
    if (found > lastIdx) parts.push(text.slice(lastIdx, found));
    parts.push(<mark key={found} className="search-highlight">{text.slice(found, found + query.length)}</mark>);
    lastIdx = found + query.length;
    searchFrom = lastIdx;
  }
  if (lastIdx < text.length) parts.push(text.slice(lastIdx));
  return <>{parts}</>;
}

/* ── Cache Entry Card ── */
function CacheEntryCard({
  entry,
  filename,
  projectId,
  onEntryChange,
  onDelete,
  highlightQuery,
  nameDict,
  rating }: {
  entry: CacheEntry;
  filename: string;
  projectId: string;
  onEntryChange: (index: number, field: keyof CacheEntry, value: string) => void;
  onDelete: (index: number) => void;
  highlightQuery?: string;
  nameDict: Map<string, string>;
  rating?: 'R' | 'G';
}) {
  const hasProblem = !!entry.problem;
  const rawSpeaker = Array.isArray(entry.name) ? entry.name.join('/') : entry.name || '—';
  const speaker = rawSpeaker !== '—'
    ? (Array.isArray(entry.name)
        ? entry.name.map((s) => resolveSpeakerName(s, nameDict)).join('/')
        : resolveSpeakerName(rawSpeaker, nameDict))
    : rawSpeaker;
  const [expanded, setExpanded] = useState(false);

  return (
    <article className={`cache-card ${hasProblem ? 'cache-card--problem' : ''}`} data-cache-index={entry.index}>
      <div className="cache-card__row">
        <span className="cache-card__field-label">#{entry.index}</span>
        {rating && (
          <span
            className={`cache-card__pill cache-card__pill--rating-${rating.toLowerCase()}`}
            title={rating === 'R' ? t('文本掃描分級：R') : t('文本掃描分級：G')}
          >
            {rating}
          </span>
        )}
        {speaker !== '—' && (
          <span className="cache-card__pill cache-card__pill--speaker" style={speakerStyle(rawSpeaker)}>{speaker}</span>
        )}
        {hasProblem && (
          <div className="cache-card__problem-slot">
            <span className="cache-card__pill cache-card__pill--problem" title={entry.problem}>{entry.problem}</span>
          </div>
        )}
        <div className="cache-card__spacer" />
        {entry.trans_by && (
          <span className="cache-card__pill cache-card__pill--engine">{entry.trans_by}</span>
        )}
        <button
          type="button"
          className="cache-card__expand"
          onClick={() => setExpanded(!expanded)}
          title={expanded ? t('收起') : t('展开详情')}
        >
          {expanded ? '▾' : '▸'}
        </button>
        <button
          type="button"
          className="cache-card__delete"
          onClick={() => onDelete(entry.index)}
          title={t('删除此条')}
        >
          ✕
        </button>
      </div>

      <div className="cache-card__fields">
        {/* 折叠态：原文 + 译文 */}
        {!expanded && (
          <>
            <div className="cache-card__field">
              <span className="cache-card__field-label">{t('原文')}</span>
              <div className="cache-card__input-wrap">
                <span className="cache-card__readonly-input" title={escapeControlChars(src(entry))}>
                  {highlightQuery
                    ? <HighlightText text={escapeControlChars(src(entry))} query={highlightQuery} />
                    : escapeControlChars(src(entry))}
                </span>
              </div>
            </div>
            <div className="cache-card__field">
              <span className="cache-card__field-label">{t('译文')}</span>
              <div className="cache-card__input-wrap">
                <input
                  className="cache-card__input cache-card__input--zh"
                  value={escapeControlChars(dst(entry))}
                  onChange={(e) => onEntryChange(entry.index, dstEditField(entry), unescapeControlChars(e.target.value))}
                  placeholder={t('译文')}
                  title={escapeControlChars(dst(entry))}
                />
                {highlightQuery && (
                  <span className="cache-card__input-overlay cache-card__input-overlay--zh">
                    <HighlightText text={escapeControlChars(dst(entry))} query={highlightQuery} />
                  </span>
                )}
              </div>
            </div>
          </>
        )}
        {/* 展开态：五个字段 */}
        {expanded && (
          <>
            <div className="cache-card__field cache-card__field--textarea">
              <span className="cache-card__field-label">pre_src</span>
              <div className="cache-card__readonly-textarea">
                {escapeControlChars(entry.pre_src || '')}
              </div>
            </div>
            <div className="cache-card__field cache-card__field--textarea">
              <span className="cache-card__field-label">post_src</span>
              <div className="cache-card__readonly-textarea">
                {highlightQuery
                  ? <HighlightText text={escapeControlChars(src(entry))} query={highlightQuery} />
                  : escapeControlChars(src(entry))}
              </div>
            </div>
            <div className="cache-card__field cache-card__field--textarea">
              <span className="cache-card__field-label">pre_dst</span>
              <textarea
                className="cache-card__textarea cache-card__textarea--zh"
                value={escapeControlChars(entry.pre_dst || entry.pre_zh || '')}
                onChange={(e) => onEntryChange(entry.index, 'pre_dst', unescapeControlChars(e.target.value))}
                placeholder={t('预翻译')}
                rows={3}
              />
            </div>
            <div className="cache-card__field cache-card__field--textarea">
              <span className="cache-card__field-label">proofread</span>
              <textarea
                className="cache-card__textarea cache-card__textarea--zh"
                value={escapeControlChars(entry.proofread_dst || entry.proofread_zh || '')}
                onChange={(e) => onEntryChange(entry.index, 'proofread_dst', unescapeControlChars(e.target.value))}
                placeholder={t('校对')}
                rows={3}
              />
            </div>
            <div className="cache-card__field cache-card__field--textarea">
              <span className="cache-card__field-label">preview</span>
              <div className="cache-card__readonly-textarea">
                {escapeControlChars(entry.post_dst_preview || entry.post_zh_preview || '')}
              </div>
            </div>
          </>
        )}
      </div>
    </article>
  );
}

/* ── Search Result Card ── */
function SearchResultCard({
  result,
  query,
  onJumpToFile,
  nameDict,
  selected,
  onSelect,
  onContextMenu,
  idx }: {
  result: CacheSearchResult;
  query: string;
  onJumpToFile: (filename: string, index: number, expectSrc?: string) => void;
  nameDict: Map<string, string>;
  selected: boolean;
  onSelect: () => void;
  onContextMenu: (event: React.MouseEvent<HTMLButtonElement>) => void;
  idx: number;
}) {
  const rawSpeaker = Array.isArray(result.speaker) ? result.speaker.join('/') : result.speaker || '—';
  const speaker = rawSpeaker !== '—'
    ? (Array.isArray(result.speaker)
        ? result.speaker.map((s) => resolveSpeakerName(s, nameDict)).join('/')
        : resolveSpeakerName(rawSpeaker, nameDict))
    : rawSpeaker;

  return (
    <button
      type="button"
      className={`search-result-card${selected ? ' search-result-card--selected' : ''}`}
      data-search-idx={idx}
      onClick={() => { onSelect(); onJumpToFile(result.filename, result.index, result.post_src); }}
      onContextMenu={(e) => {
        e.preventDefault();
        onSelect();
        onContextMenu(e);
      }}
      title={t('跳转到 {0} #{1}', result.filename, result.index)}
    >
      <div className="search-result-card__header">
        {(result.match_src || result.match_dst || result.match_problem) && (
          <span className="search-result-card__match-badges">
            {result.match_src && <span className="search-result-card__badge search-result-card__badge--src">{t('原文')}</span>}
            {result.match_dst && <span className="search-result-card__badge search-result-card__badge--dst">{t('译文')}</span>}
            {result.match_problem && <span className="search-result-card__badge search-result-card__badge--problem">{t('问题')}</span>}
          </span>
        )}
        <span className="search-result-card__file">{result.filename}</span>
      </div>
      {(result.index !== undefined || speaker !== '—' || result.problem) && (
        <div className="search-result-card__tags">
          <span className="search-result-card__index">#{result.index}</span>
          {speaker !== '—' && (
            <span className="search-result-card__speaker" style={{ color: `hsl(${speakerHue(rawSpeaker)}, 55%, 32%)` }}>{speaker}</span>
          )}
          {result.problem && <span className="search-result-card__problem">{result.problem}</span>}
        </div>
      )}
      {result.post_src && (
        <div className="search-result-card__line">
          <span className="search-result-card__label">{t('原文')}</span>
          <span className="search-result-card__text" title={escapeControlChars(result.post_src)}><HighlightText text={escapeControlChars(result.post_src)} query={query} /></span>
        </div>
      )}
      {result.pre_dst && (
        <div className="search-result-card__line">
          <span className="search-result-card__label">{t('译文')}</span>
          <span className="search-result-card__text search-result-card__text--dst" title={escapeControlChars(result.pre_dst)}><HighlightText text={escapeControlChars(result.pre_dst)} query={query} /></span>
        </div>
      )}
      {/* 有问题时显示实际输出预览（问题是对译后处理文本检查的，可能与可编辑译文不同） */}
      {result.problem && result.post_dst_preview && result.post_dst_preview !== result.pre_dst && (
        <div className="search-result-card__line">
          <span className="search-result-card__label">{t('输出')}</span>
          <span className="search-result-card__text search-result-card__text--dst" title={escapeControlChars(result.post_dst_preview)}><HighlightText text={escapeControlChars(result.post_dst_preview)} query={query} /></span>
        </div>
      )}
    </button>
  );
}

/* ── Main Page ── */
export function ProjectCachePage({ ctx, active = true }: { ctx: ProjectPageContext; active?: boolean }) {
  const { projectId, configFileName } = ctx;
  const { nameDict } = useNameDict(projectId);
  const [cacheBrowserFontSize, setCacheBrowserFontSize] = useState(() => getCacheBrowserFontSizePreference());

  const [cacheFiles, setCacheFiles] = useState<FileEntry[]>([]);
  const [cacheDir, setCacheDir] = useState<string>('');
  const [selectedFile, setSelectedFile] = useState<string | null>(null);
  const [entries, setEntries] = useState<CacheEntry[]>([]);
  /** 每个文件的条目缓存（含未保存修改），mount 后指向当前项目桶中的 Map */
  const entriesMapRef = useRef<Map<string, CacheEntry[]>>(new Map());
  /** 有未保存修改的文件集合 */
  const [dirtyFiles, setDirtyFiles] = useState<Set<string>>(new Set());

  /**
   * 按 projectId 分桶保存本页状态，跨项目切换时既不串数据、也不丢 dirty 编辑与选择。
   * 桶的内容会在 projectId 变化时先 snapshot 旧项目，再恢复或新建新项目的桶。
   */
  type ProjectBucket = {
    cacheFiles: FileEntry[];
    cacheDir: string;
    selectedFile: string | null;
    dirtyFiles: Set<string>;
    entries: Map<string, CacheEntry[]>;
    scrollPositions: Map<string, number>;
    sidebarTab: SidebarTab;
    searchQuery: string;
    searchField: CacheSearchField;
    searchResults: CacheSearchResult[];
    searchTotal: number;
    replaceQuery: string;
    replaceWith: string;
    replaceField: CacheReplaceField;
    showReplace: boolean;
  };

  useEffect(() => {
    const handleCacheBrowserFontSizeChange = () => {
      setCacheBrowserFontSize(getCacheBrowserFontSizePreference());
    };

    window.addEventListener(CACHE_BROWSER_FONT_SIZE_CHANGE_EVENT, handleCacheBrowserFontSizeChange as EventListener);
    return () => {
      window.removeEventListener(CACHE_BROWSER_FONT_SIZE_CHANGE_EVENT, handleCacheBrowserFontSizeChange as EventListener);
    };
  }, []);

  const cacheBrowserFontStyle = {
    '--cache-font-base': `${cacheBrowserFontSize}px`,
    '--cache-font-sm': `${Math.max(10, cacheBrowserFontSize - 1)}px`,
    '--cache-font-xs': `${Math.max(9, cacheBrowserFontSize - 2)}px`,
    '--cache-font-xxs': `${Math.max(8, cacheBrowserFontSize - 3)}px`,
  } as CSSProperties;
  const bucketsRef = useRef<Map<string, ProjectBucket>>(new Map());
  const lastProjectIdRef = useRef<string>('');
  const [loading, setLoading] = useState(true);
  const [refreshingFiles, setRefreshingFiles] = useState(false);
  const [loadingEntries, setLoadingEntries] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const activeRef = useRef(active);
  const [searchTerm, setSearchTerm] = useState('');
  const [filterProblems, setFilterProblems] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savingAll, setSavingAll] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);

  const handleRevealCacheFiles = useCallback(async (filenames: string[]) => {
    if (!cacheDir || filenames.length === 0) return;
    const baseDir = cacheDir.replace(/[\\/]+$/, '');
    setLocalError(null);

    try {
      for (const filename of filenames) {
        await invoke('reveal_file', { path: `${baseDir}\\${filename}` });
      }
    } catch (err) {
      setLocalError(normalizeError(err, t('在文件管理器中浏览失败')));
    }
  }, [cacheDir]);

  // Tab state
  const [sidebarTab, setSidebarTab] = useState<SidebarTab>('files');

  // Sidebar width (draggable) with persistence
  const SIDEBAR_WIDTH_KEY = 'galtransl.cache.sidebarWidth';
  const SIDEBAR_MIN = 180;
  const SIDEBAR_MAX = 560;
  const [sidebarWidth, setSidebarWidth] = useState<number>(() => {
    try {
      const v = Number(localStorage.getItem(SIDEBAR_WIDTH_KEY));
      if (Number.isFinite(v) && v >= SIDEBAR_MIN && v <= SIDEBAR_MAX) return v;
    } catch {}
    return 240;
  });
  const [resizing, setResizing] = useState(false);
  const layoutRef = useRef<HTMLDivElement | null>(null);
  const handleResizerPointerDown = useCallback((e: React.PointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    const layoutEl = layoutRef.current;
    if (!layoutEl) return;
    setResizing(true);
    const onMove = (ev: PointerEvent) => {
      const rect = layoutEl.getBoundingClientRect();
      const next = Math.min(SIDEBAR_MAX, Math.max(SIDEBAR_MIN, ev.clientX - rect.left));
      setSidebarWidth(next);
    };
    const onUp = () => {
      setResizing(false);
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onUp);
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onUp);
  }, []);
  useEffect(() => {
    try { localStorage.setItem(SIDEBAR_WIDTH_KEY, String(sidebarWidth)); } catch {}
  }, [sidebarWidth]);

  // Global search state
  const [searchQuery, setSearchQuery] = useState('');
  const [searchField, setSearchField] = useState<CacheSearchField>('all');
  const [searchResults, setSearchResults] = useState<CacheSearchResult[]>([]);
  const [searching, setSearching] = useState(false);
  const [searchTotal, setSearchTotal] = useState(0);
  const [selectedSearchIdx, setSelectedSearchIdx] = useState(-1);
  const searchTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const searchResultsRef = useRef<HTMLDivElement>(null);

  // Problems tab state
  const [problems, setProblems] = useState<ProblemEntry[]>([]);
  const [loadingProblems, setLoadingProblems] = useState(false);
  const [aiReviewLoading, setAIReviewLoading] = useState(false);
  const [aiApplying, setAIApplying] = useState(false);
  const [aiReview, setAIReview] = useState<AIAssistReviewResponse | null>(null);
  const [selectedAIProposals, setSelectedAIProposals] = useState<Set<number>>(new Set());

  // ── 文本掃描（分級＋語彙候補） ──
  const [scanStatus, setScanStatus] = useState<AIScanStatus | null>(null);
  const [scanResults, setScanResults] = useState<AIScanResults | null>(null);
  const [scanBusy, setScanBusy] = useState(false);
  const [scanMode, setScanMode] = useState<AIScanMode>('rating_vocab');
  const scanPrevStatusRef = useRef<string>('');

  const refreshScanStatus = useCallback(async () => {
    try {
      setScanStatus(await fetchAIScanStatus(projectId));
    } catch {
      // 後端未啟動時靜默
    }
  }, [projectId]);

  const loadScanResults = useCallback(async () => {
    try {
      setScanResults(await fetchAIScanResults(projectId, configFileName));
    } catch {
      // 尚無結果時靜默
    }
  }, [projectId, configFileName]);

  useEffect(() => {
    if (sidebarTab !== 'scan') return;
    void refreshScanStatus();
    void loadScanResults();
  }, [sidebarTab, refreshScanStatus, loadScanResults]);

  const scanRunning = scanStatus?.status === 'running' || scanStatus?.status === 'pending';

  useEffect(() => {
    if (!scanRunning) return;
    const timer = setInterval(() => { void refreshScanStatus(); }, 2000);
    return () => clearInterval(timer);
  }, [scanRunning, refreshScanStatus]);

  useEffect(() => {
    const current = scanStatus?.status ?? '';
    const prev = scanPrevStatusRef.current;
    scanPrevStatusRef.current = current;
    if ((prev === 'running' || prev === 'pending') && (current === 'completed' || current === 'stopped' || current === 'failed')) {
      void loadScanResults();
    }
  }, [scanStatus?.status, loadScanResults]);

  const handleScanStart = useCallback(async (files?: string[]) => {
    setScanBusy(true);
    setLocalError(null);
    try {
      const payload: { config_file_name: string; files?: string[]; mode?: AIScanMode } = {
        config_file_name: configFileName,
        mode: scanMode,
      };
      if (files && files.length > 0) payload.files = files;
      setScanStatus(await startAIScan(projectId, payload));
    } catch (err) {
      setLocalError(normalizeError(err, t('文本掃描啟動失敗')));
    } finally {
      setScanBusy(false);
    }
  }, [projectId, configFileName, scanMode]);

  const handleScanStop = useCallback(async () => {
    setScanBusy(true);
    try {
      setScanStatus(await stopAIScan(projectId));
    } catch (err) {
      setLocalError(normalizeError(err, t('停止文本掃描失敗')));
    } finally {
      setScanBusy(false);
    }
  }, [projectId]);

  const ratingsByStem = useMemo(() => {
    const map = new Map<string, Record<string, 'R' | 'G'>>();
    if (scanResults) {
      for (const [fname, table] of Object.entries(scanResults.ratings)) {
        map.set(fileStem(fname), table);
      }
    }
    return map;
  }, [scanResults]);

  const scanRatingStats = useMemo(() => {
    let rLines = 0;
    let totalLines = 0;
    for (const table of ratingsByStem.values()) {
      for (const value of Object.values(table)) {
        totalLines += 1;
        if (value === 'R') rLines += 1;
      }
    }
    return { rLines, totalLines };
  }, [ratingsByStem]);
  // Retransl keyword popover editor
  const [retranslEditor, setRetranslEditor] = useState<{
    type: string;
    draft: string;
    anchor: { top: number; left: number };
  } | null>(null);
  const retranslPopoverRef = useRef<HTMLDivElement | null>(null);
  const retranslInputRef = useRef<HTMLInputElement | null>(null);

  // File multi-select state
  const [selectedFiles, setSelectedFiles] = useState<Set<string>>(new Set());
  const [contextMenu, setContextMenu] = useState<CacheContextMenuState | null>(null);
  const contextMenuRef = useRef<HTMLDivElement | null>(null);

  // Replace state
  const [replaceQuery, setReplaceQuery] = useState('');
  const [replaceWith, setReplaceWith] = useState('');
  const [replaceField, setReplaceField] = useState<CacheReplaceField>('dst');
  const [showReplace, setShowReplace] = useState(false);
  const [replacing, setReplacing] = useState(false);
  const [replacePreview, setReplacePreview] = useState<CacheReplaceFileDetail[] | null>(null);
  const [replacePreviewTotal, setReplacePreviewTotal] = useState(0);

  // Scroll-to-entry after clicking search result
  const [scrollTarget, setScrollTarget] = useState<{ index: number; src?: string } | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);
  const scrollPositionsRef = useRef<Map<string, number>>(new Map());
  const pendingScrollRestoreRef = useRef<{ file: string; top: number } | null>(null);

  // Post-load enter animation for cache list
  const [listEntering, setListEntering] = useState(false);
  const listEnterTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingListEnterRef = useRef(false);

  /** 当前文件是否dirty */
  const dirty = selectedFile != null && dirtyFiles.has(selectedFile);

  const rememberCurrentScrollPosition = useCallback(() => {
    if (!selectedFile || !listRef.current) return;
    scrollPositionsRef.current.set(selectedFile, listRef.current.scrollTop);
  }, [selectedFile]);

  const prepareFileSwitch = useCallback((file: string) => {
    rememberCurrentScrollPosition();
    pendingScrollRestoreRef.current = {
      file,
      top: scrollPositionsRef.current.get(file) ?? 0 };
  }, [rememberCurrentScrollPosition]);

  const loadCacheFiles = useCallback(
    async (showPageLoading = false) => {
      if (!projectId) return;
      const startedAt = Date.now();
      if (showPageLoading) {
        setLoading(true);
      } else {
        setRefreshingFiles(true);
      }
      setError(null);
      try {
        const res = await fetchProjectCache(projectId);
        const files = res.files.filter((f) => f.is_file && f.name.endsWith('.json'));
        setCacheFiles(files);
        setCacheDir(res.cache_dir || '');
        setSelectedFile((prev) => (prev && files.some((file) => file.name === prev) ? prev : null));
      } catch (err) {
        setError(normalizeError(err, t('加载缓存列表失败')));
      } finally {
        if (showPageLoading) {
          setLoading(false);
        } else {
          const elapsedMs = Date.now() - startedAt;
          const minReachedMs = Math.max(elapsedMs, MIN_REFRESH_SPIN_MS);
          const remainToFullCycleMs = (REFRESH_SPIN_CYCLE_MS - (minReachedMs % REFRESH_SPIN_CYCLE_MS)) % REFRESH_SPIN_CYCLE_MS;
          const remainMs = Math.max(0, MIN_REFRESH_SPIN_MS - elapsedMs) + remainToFullCycleMs;
          if (remainMs > 0) {
            await new Promise<void>((resolve) => window.setTimeout(resolve, remainMs));
          }
          setRefreshingFiles(false);
        }
      }
    },
    [projectId],
  );

  // 按 projectId 切换状态桶：先 snapshot 旧项目，再恢复或新建新项目的桶。
  // 该 effect 是本页跨项目状态保留的核心入口。
  useEffect(() => {
    if (!projectId) return;
    const prev = lastProjectIdRef.current;
    if (prev && prev !== projectId) {
      // snapshot 旧项目（此时 state 闭包仍是旧项目的数据，刚好用于写回）
      const prevBucket: ProjectBucket = bucketsRef.current.get(prev) ?? {
        cacheFiles: [],
        cacheDir: '',
        selectedFile: null,
        dirtyFiles: new Set(),
        entries: new Map(),
        scrollPositions: new Map(),
        sidebarTab: 'files',
        searchQuery: '',
        searchField: 'all',
        searchResults: [],
        searchTotal: 0,
        replaceQuery: '',
        replaceWith: '',
        replaceField: 'dst',
        showReplace: false,
      };
      prevBucket.cacheFiles = cacheFiles;
      prevBucket.cacheDir = cacheDir;
      prevBucket.selectedFile = selectedFile;
      prevBucket.dirtyFiles = dirtyFiles;
      prevBucket.entries = entriesMapRef.current;
      prevBucket.scrollPositions = scrollPositionsRef.current;
      prevBucket.sidebarTab = sidebarTab;
      prevBucket.searchQuery = searchQuery;
      prevBucket.searchField = searchField;
      prevBucket.searchResults = searchResults;
      prevBucket.searchTotal = searchTotal;
      prevBucket.replaceQuery = replaceQuery;
      prevBucket.replaceWith = replaceWith;
      prevBucket.replaceField = replaceField;
      prevBucket.showReplace = showReplace;
      bucketsRef.current.set(prev, prevBucket);
    }
    lastProjectIdRef.current = projectId;

    const existing = bucketsRef.current.get(projectId);
    if (existing) {
      // 恢复：ref 指向桶内共享 Map，state 恢复至桶内快照
      entriesMapRef.current = existing.entries;
      scrollPositionsRef.current = existing.scrollPositions;
      setCacheFiles(existing.cacheFiles);
      setCacheDir(existing.cacheDir);
      setSelectedFile(existing.selectedFile);
      setDirtyFiles(existing.dirtyFiles);
      setSidebarTab(existing.sidebarTab);
      setSearchQuery(existing.searchQuery);
      setSearchField(existing.searchField);
      setSearchResults(existing.searchResults);
      setSearchTotal(existing.searchTotal);
      setSelectedSearchIdx(-1);
      setReplaceQuery(existing.replaceQuery);
      setReplaceWith(existing.replaceWith);
      setReplaceField(existing.replaceField);
      setShowReplace(existing.showReplace);
      setReplacePreview(null);
      setReplacePreviewTotal(0);
      // 若当前选中文件在缓存 Map 中有值，切换 selectedFile 的 effect 会同步 entries
      if (!existing.selectedFile) setEntries([]);
      setLoading(false);
    } else {
      // 全新项目：重置 refs 与可见 state，然后拉取文件列表
      entriesMapRef.current = new Map();
      scrollPositionsRef.current = new Map();
      setCacheFiles([]);
      setCacheDir('');
      setSelectedFile(null);
      setDirtyFiles(new Set());
      setEntries([]);
      setSidebarTab('files');
      setSearchQuery('');
      setSearchField('all');
      setSearchResults([]);
      setSearchTotal(0);
      setSelectedSearchIdx(-1);
      setReplaceQuery('');
      setReplaceWith('');
      setReplaceField('dst');
      setShowReplace(false);
      setReplacePreview(null);
      setReplacePreviewTotal(0);
      void loadCacheFiles(true);
    }
    // 仅在 projectId 变化时运行；state 的 stale closure 正是我们需要快照的"旧值"
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  useEffect(() => {
    if (!projectId || !selectedFile) return;
    // 如果 entriesMap 中有缓存（含未保存修改），直接使用
    const cached = entriesMapRef.current.get(selectedFile);
    if (cached) {
      setEntries(cached);
      setLoadingEntries(false);
      return;
    }
    let cancelled = false;
    setLoadingEntries(true);
    fetchCacheFile(projectId, selectedFile)
      .then((res) => {
        if (!cancelled) {
          setEntries(res.entries);
          entriesMapRef.current.set(selectedFile, res.entries);
        }
      })
      .catch((err) => {
        if (!cancelled) setError(normalizeError(err, t('加载缓存内容失败')));
      })
      .finally(() => {
        if (!cancelled) setLoadingEntries(false);
      });
    return () => { cancelled = true; };
  }, [projectId, selectedFile]);

  const runGlobalSearch = useCallback(async () => {
    if (!projectId || !searchQuery.trim()) {
      setSearchResults([]);
      setSearchTotal(0);
      setSelectedSearchIdx(-1);
      return;
    }
    setSearching(true);
    try {
      const res = await searchCache(projectId, searchQuery.trim(), searchField);
      setSearchResults(res.results);
      setSearchTotal(res.total);
      setSelectedSearchIdx(-1);
    } catch (err) {
      setLocalError(normalizeError(err, t('全局搜索失败')));
      setSearchResults([]);
      setSearchTotal(0);
    } finally {
      setSearching(false);
    }
  }, [projectId, searchField, searchQuery]);

  const refreshCurrentFile = useCallback(async () => {
    if (!projectId || !selectedFile || dirtyFiles.has(selectedFile)) return;
    setLoadingEntries(true);
    try {
      const res = await fetchCacheFile(projectId, selectedFile);
      entriesMapRef.current.set(selectedFile, res.entries);
      setEntries(res.entries);
    } catch (err) {
      setLocalError(normalizeError(err, t('刷新缓存内容失败')));
    } finally {
      setLoadingEntries(false);
    }
  }, [dirtyFiles, projectId, selectedFile]);

  useEffect(() => {
    if (!selectedFile) {
      pendingScrollRestoreRef.current = null;
      return;
    }
    if (loadingEntries) return;
    const pendingRestore = pendingScrollRestoreRef.current;
    if (!pendingRestore || pendingRestore.file !== selectedFile) return;
    const frame = requestAnimationFrame(() => {
      if (!listRef.current) return;
      listRef.current.scrollTop = pendingRestore.top;
      scrollPositionsRef.current.set(selectedFile, pendingRestore.top);
      if (pendingScrollRestoreRef.current?.file === selectedFile) {
        pendingScrollRestoreRef.current = null;
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [selectedFile, loadingEntries, entries]);

  useEffect(() => {
    if (!selectedFile) {
      pendingListEnterRef.current = false;
      setListEntering(false);
      if (listEnterTimerRef.current) {
        clearTimeout(listEnterTimerRef.current);
        listEnterTimerRef.current = null;
      }
      return;
    }
    if (loadingEntries || !pendingListEnterRef.current) return;
    if (listEnterTimerRef.current) {
      clearTimeout(listEnterTimerRef.current);
    }
    pendingListEnterRef.current = false;
    setListEntering(true);
    listEnterTimerRef.current = setTimeout(() => {
      setListEntering(false);
      listEnterTimerRef.current = null;
    }, 300);
    return () => {
      if (listEnterTimerRef.current) {
        clearTimeout(listEnterTimerRef.current);
        listEnterTimerRef.current = null;
      }
    };
  }, [selectedFile, loadingEntries]);

  // Scroll to entry after jumping from search result
  useEffect(() => {
    if (scrollTarget === null || loadingEntries) return;
    // Small delay to ensure DOM is rendered
    const timer = setTimeout(() => {
      // 删除条目后 index 会整段位移，搜索/问题列表里的 index 可能已过期；
      // 先用原文内容校正跳转目标（多处同文时取离原 index 最近的一条）
      let targetIndex = scrollTarget.index;
      if (scrollTarget.src) {
        const at = entries.find((e) => e.index === targetIndex);
        if (!at || src(at) !== scrollTarget.src) {
          let best: number | null = null;
          for (const e of entries) {
            if (src(e) !== scrollTarget.src) continue;
            if (best === null
                || Math.abs(e.index - scrollTarget.index) < Math.abs(best - scrollTarget.index)) {
              best = e.index;
            }
          }
          if (best !== null) targetIndex = best;
        }
      }
      const scope = listRef.current ?? document;
      const el = scope.querySelector(`[data-cache-index="${targetIndex}"]`);
      if (el) {
        el.scrollIntoView({ behavior: 'instant', block: 'center' });
        if (selectedFile && listRef.current) {
          scrollPositionsRef.current.set(selectedFile, listRef.current.scrollTop);
        }
        el.classList.add('cache-card--highlight');
        setTimeout(() => el.classList.remove('cache-card--highlight'), 2000);
      }
      setScrollTarget(null);
    }, 100);
    return () => clearTimeout(timer);
  }, [scrollTarget, loadingEntries, selectedFile, entries]);

  // Auto-search with debounce
  useEffect(() => {
    if (!searchQuery.trim()) {
      setSearchResults([]);
      setSearchTotal(0);
      setSelectedSearchIdx(-1);
      return;
    }
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current);
    searchTimerRef.current = setTimeout(() => {
      void runGlobalSearch();
    }, 400);
    return () => { if (searchTimerRef.current) clearTimeout(searchTimerRef.current); };
  }, [runGlobalSearch, searchQuery]);

  // Scroll selected search result into view
  useEffect(() => {
    if (selectedSearchIdx < 0 || !searchResultsRef.current) return;
    const el = searchResultsRef.current.querySelector(`[data-search-idx="${selectedSearchIdx}"]`) as HTMLElement | null;
    el?.scrollIntoView({ block: 'nearest' });
  }, [selectedSearchIdx]);

  const filteredEntries = entries.filter((e) => {
    if (filterProblems && !e.problem) return false;
    if (searchTerm) {
      const term = searchTerm.toLowerCase();
      return (
        (src(e)?.toLowerCase().includes(term)) ||
        (dst(e)?.toLowerCase().includes(term))
      );
    }
    return true;
  });

  const total = entries.length;
  const translated = entries.filter((e) => dst(e)).length;
  const withProblems = entries.filter((e) => e.problem).length;

  const handleEntryChange = (index: number, field: keyof CacheEntry, value: string) => {
    setEntries((prev) => {
      const next = prev.map((e) => (e.index === index ? { ...e, [field]: value } : e));
      if (selectedFile) entriesMapRef.current.set(selectedFile, next);
      return next;
    });
    if (selectedFile) {
      setDirtyFiles((prev) => new Set(prev).add(selectedFile));
    }
    setInfo(null);
  };

  const handleDelete = (index: number) => {
    if (!selectedFile) return;
    setEntries((prev) => {
      const next = prev.filter((e) => e.index !== index);
      // Re-index remaining entries
      const reindexed = next.map((e, i) => ({ ...e, index: i }));
      entriesMapRef.current.set(selectedFile, reindexed);
      return reindexed;
    });
    // 条目重编号后，搜索结果与问题列表里同文件的旧 index 会整段位移，
    // 就地同步修正，否则后续跳转全部错位
    setSearchResults((prev) => prev
      .filter((r) => !(r.filename === selectedFile && r.index === index))
      .map((r) => (r.filename === selectedFile && r.index > index
        ? { ...r, index: r.index - 1 } : r)));
    setProblems((prev) => prev
      .filter((p) => !(p.filename === selectedFile && p.index === index))
      .map((p) => (p.filename === selectedFile && p.index > index
        ? { ...p, index: p.index - 1 } : p)));
    setDirtyFiles((prev) => new Set(prev).add(selectedFile));
    setInfo(null);
  };

  const handleSave = async (filename?: string) => {
    const targetFile = filename || selectedFile;
    if (!targetFile) return;
    const targetEntries = entriesMapRef.current.get(targetFile);
    if (!targetEntries) return;
    setSaving(true);
    setLocalError(null);
    setInfo(null);
    try {
      const res = await saveCacheFile(projectId, targetFile, targetEntries, configFileName);
      const savedEntries = res.entries || targetEntries;
      entriesMapRef.current.set(targetFile, savedEntries);
      // 如果保存的是当前打开的文件，同步 entries 状态
      if (targetFile === selectedFile) {
        setEntries(savedEntries);
      }
      setDirtyFiles((prev) => {
        const next = new Set(prev);
        next.delete(targetFile);
        return next;
      });
      setInfo(targetFile === selectedFile ? t('已保存并重建缓存') : t('已保存 {0}', targetFile));
      // 保存后缓存已重建，刷新搜索结果与问题列表，使其 index 与新缓存对齐
      if (searchQuery.trim()) void runGlobalSearch();
      if (problems.length > 0) void loadProblems();
    } catch (err) {
      setLocalError(normalizeError(err, t('保存缓存失败')));
    } finally {
      setSaving(false);
    }
  };

  /** 保存所有有修改的文件 */
  const handleSaveAll = async () => {
    const filesToSave = Array.from(dirtyFiles);
    if (filesToSave.length === 0) return;
    setSavingAll(true);
    setLocalError(null);
    setInfo(null);
    const savedFiles: string[] = [];
    let lastError: string | null = null;
    for (const file of filesToSave) {
      const fileEntries = entriesMapRef.current.get(file);
      if (!fileEntries) continue;
      try {
        const res = await saveCacheFile(projectId, file, fileEntries, configFileName);
        const savedEntries = res.entries || fileEntries;
        entriesMapRef.current.set(file, savedEntries);
        if (file === selectedFile) {
          setEntries(savedEntries);
        }
        savedFiles.push(file);
      } catch (err) {
        lastError = normalizeError(err, t('保存 {0} 失败', file));
      }
    }
    // 清除成功保存的文件的 dirty 标记
    setDirtyFiles((prev) => {
      const next = new Set(prev);
      for (const f of savedFiles) next.delete(f);
      return next;
    });
    if (lastError) {
      setLocalError(lastError);
    } else {
      setInfo(t('已保存 {0} 个文件', savedFiles.length));
    }
    // 保存后缓存已重建，刷新搜索结果与问题列表，使其 index 与新缓存对齐
    if (savedFiles.length > 0) {
      if (searchQuery.trim()) void runGlobalSearch();
      if (problems.length > 0) void loadProblems();
    }
    setSavingAll(false);
  };

  // Load problems when switching to problems tab
  const loadProblems = useCallback(async () => {
    if (!projectId) return;
    setLoadingProblems(true);
    try {
      const res = await fetchProjectProblems(projectId);
      setProblems(res.problems);
    } catch (err) {
      setLocalError(normalizeError(err, t('加载问题列表失败')));
    } finally {
      setLoadingProblems(false);
    }
  }, [projectId]);

  const refreshVisibleData = useCallback(async () => {
    if (!projectId) return;
    await Promise.allSettled([
      loadCacheFiles(),
      runGlobalSearch(),
      loadProblems(),
      refreshCurrentFile(),
    ]);
  }, [loadCacheFiles, loadProblems, projectId, refreshCurrentFile, runGlobalSearch]);

  useEffect(() => {
    const wasActive = activeRef.current;
    activeRef.current = active;
    if (!active || wasActive === active) return;
    void refreshVisibleData();
  }, [active, refreshVisibleData]);

  // Close retransl popover on outside click / Escape
  useEffect(() => {
    if (!retranslEditor) return;
    const onPointerDown = (e: MouseEvent) => {
      const pop = retranslPopoverRef.current;
      if (!pop) return;
      if (pop.contains(e.target as Node)) return;
      // Ignore the +/toggle button so it can toggle the popover itself
      if ((e.target as HTMLElement).closest?.('.cache-problems-group__retransl')) return;
      setRetranslEditor(null);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setRetranslEditor(null);
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [retranslEditor]);

  // Problems grouped by type
  const problemStats = useMemo(() => {
    const stats: Record<string, ProblemEntry[]> = {};
    for (const p of problems) {
      // 一个句子的 problem 字段可能包含多个以 ", " 分隔的问题，需分别计入各自类型
      const rawProblems = String(p.problem || '')
        .split(/,\s*/)
        .map((s) => s.trim())
        .filter(Boolean);
      const types = new Set<string>();
      for (const item of rawProblems) {
        const type = item.split('：')[0].trim();
        if (type) types.add(type);
      }
      if (types.size === 0) continue;
      for (const type of types) {
        if (!stats[type]) stats[type] = [];
        stats[type].push(p);
      }
    }
    return Object.entries(stats).sort((a, b) => b[1].length - a[1].length) as [string, ProblemEntry[]][];
  }, [problems]);

  // Jump from problem to search tab
  const handleProblemClick = useCallback((problemType: string) => {
    setSidebarTab('search');
    setSearchField('problem');
    setSearchQuery(problemType);
  }, []);

  // Add problem keyword to retranslKey config
  const handleAddToRetranslKey = useCallback(async (keyword: string) => {
    if (!projectId || !configFileName) return;
    try {
      const res = await fetchProjectConfig(projectId, configFileName);
      const config = res.config;
      const common = (config.common as Record<string, unknown>) || {};
      const existingKeys: string[] = Array.isArray(common.retranslKey) ? common.retranslKey : [];
      if (existingKeys.includes(keyword)) {
        setInfo(t('「{0}」已在重翻关键字列表中', keyword));
        return;
      }
      common.retranslKey = [...existingKeys, keyword];
      config.common = common;
      await updateProjectConfig(projectId, { config, config_file_name: configFileName });
      setInfo(t('已将「{0}」加入重翻关键字', keyword));
    } catch (err) {
      setLocalError(normalizeError(err, t('添加重翻关键字失败')));
    }
  }, [projectId, configFileName]);

  const handleAIReview = useCallback(async (items: ProblemEntry[], mode: AIAssistMode) => {
    if (!projectId || items.length === 0) return;
    setAIReviewLoading(true);
    setLocalError(null);
    setInfo(null);
    try {
      const unique = new Map<string, { filename: string; index: number }>();
      for (const item of items) {
        unique.set(`${item.filename}:${item.index}`, { filename: item.filename, index: item.index });
      }
      const result = await reviewWithAIAssist(projectId, {
        config_file_name: configFileName,
        mode,
        selections: Array.from(unique.values()),
      });
      setAIReview(result);
      setSelectedAIProposals(new Set(
        result.proposals
          .filter((proposal) => proposal.action === 'replace' && proposal.validationErrors.length === 0)
          .map((proposal) => proposal.selectionId),
      ));
    } catch (err) {
      setLocalError(normalizeError(err, t('AI Assist 審查失敗')));
    } finally {
      setAIReviewLoading(false);
    }
  }, [configFileName, projectId]);

  const handleApplyAIReview = useCallback(async () => {
    if (!projectId || !aiReview) return;
    const proposals = aiReview.proposals.filter((proposal) => selectedAIProposals.has(proposal.selectionId));
    if (proposals.length === 0) return;
    setAIApplying(true);
    setLocalError(null);
    try {
      const result = await applyAIAssistProposals(projectId, {
        config_file_name: configFileName,
        mode: aiReview.mode,
        proposals,
      });
      setInfo(aiReview.mode === 'repair'
        ? t('AI Assist 已套用 {0} 筆校對；略過 {1} 筆', result.applied.length, result.skipped.length)
        : t('AI Assist 已儲存 {0} 筆譯前 override；下次重翻時生效', result.applied.length));
      setAIReview(null);
      setSelectedAIProposals(new Set());
      await refreshVisibleData();
    } catch (err) {
      setLocalError(normalizeError(err, t('套用 AI Assist 提案失敗')));
    } finally {
      setAIApplying(false);
    }
  }, [aiReview, configFileName, projectId, refreshVisibleData, selectedAIProposals]);

  const handleSelectFile = (file: string) => {
    if (file === selectedFile) return;
    // 先保存当前文件的修改到 entriesMap
    if (selectedFile) {
      entriesMapRef.current.set(selectedFile, entries);
    }
    prepareFileSwitch(file);
    const cachedEntries = entriesMapRef.current.get(file);
    pendingListEnterRef.current = true;
    setListEntering(false);
    if (listEnterTimerRef.current) {
      clearTimeout(listEnterTimerRef.current);
      listEnterTimerRef.current = null;
    }
    setEntries(cachedEntries ?? []);
    setLoadingEntries(!cachedEntries);
    setSelectedFile(file);
    setLocalError(null);
    setInfo(null);
  };

  /** 删除选中的缓存文件 */
  const handleDeleteSelectedFiles = useCallback(async (filenames: string[]) => {
    if (!projectId || filenames.length === 0) return;
    const msg = filenames.length === 1
      ? t('确定要删除缓存文件「{0}」吗？此操作不可撤销。', filenames[0])
      : t('确定要删除 {0} 个缓存文件吗？此操作不可撤销。', filenames.length);
    if (!confirm(msg)) return;
    try {
      const res = await deleteCacheFiles(projectId, filenames);
      // 清除已删除文件的 entriesMap 和 dirtyFiles
      for (const f of res.deleted_files) {
        entriesMapRef.current.delete(f);
      }
      setDirtyFiles((prev) => {
        const next = new Set(prev);
        for (const f of res.deleted_files) next.delete(f);
        return next;
      });
      // 如果当前打开的文件被删除，清空编辑区
      if (selectedFile && res.deleted_files.includes(selectedFile)) {
        setSelectedFile(null);
        setEntries([]);
      }
      setSelectedFiles((prev) => {
        const next = new Set(prev);
        for (const f of res.deleted_files) next.delete(f);
        return next;
      });
      setInfo(t('已删除 {0} 个缓存文件', res.deleted_files.length));
      // 刷新文件列表
      void loadCacheFiles();
    } catch (err) {
      setLocalError(normalizeError(err, t('删除缓存文件失败')));
    }
  }, [projectId, selectedFile, loadCacheFiles]);

  // Close context menu on outside click / Escape
  useEffect(() => {
    if (!contextMenu) return;
    const onClick = (e: MouseEvent) => {
      const menuEl = contextMenuRef.current;
      if (menuEl && menuEl.contains(e.target as Node)) return;
      setContextMenu(null);
    };
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setContextMenu(null); };
    document.addEventListener('mousedown', onClick);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onClick);
      document.removeEventListener('keydown', onKey);
    };
  }, [contextMenu]);

  // Ctrl+S: save current file; Ctrl+Shift+S: save all dirty files
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== 's') return;
      e.preventDefault();
      if (e.shiftKey) {
        if (!savingAll && dirtyFiles.size > 0) {
          void handleSaveAll();
        }
        return;
      }
      if (!saving && selectedFile && dirtyFiles.has(selectedFile)) {
        void handleSave();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [saving, savingAll, selectedFile, dirtyFiles, handleSave, handleSaveAll]);

  // Ctrl+A handler for file list
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (sidebarTab !== 'files') return;
      if ((e.ctrlKey || e.metaKey) && e.key === 'a') {
        // Only intercept if the file list area is focused / active
        const active = document.activeElement;
        const fileListEl = document.querySelector('.cache-file-list');
        if (!fileListEl) return;
        if (!fileListEl.contains(active) && active !== fileListEl) return;
        e.preventDefault();
        setSelectedFiles(new Set(cacheFiles.map((f) => f.name)));
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [sidebarTab, cacheFiles]);

  // Jump from search result to file editor
  const handleJumpToFile = (filename: string, index: number, expectSrc?: string) => {
    if (filename === selectedFile) {
      setScrollTarget({ index, src: expectSrc });
      return;
    }
    if (selectedFile) {
      entriesMapRef.current.set(selectedFile, entries);
    }
    rememberCurrentScrollPosition();
    // 跳转优先：清掉切档滚动还原，避免与跳转定位竞争
    pendingScrollRestoreRef.current = null;
    const cachedEntries = entriesMapRef.current.get(filename);
    pendingListEnterRef.current = true;
    setListEntering(false);
    if (listEnterTimerRef.current) {
      clearTimeout(listEnterTimerRef.current);
      listEnterTimerRef.current = null;
    }
    setEntries(cachedEntries ?? []);
    setLoadingEntries(!cachedEntries);
    setSelectedFile(filename);
    setScrollTarget({ index, src: expectSrc });
    setLocalError(null);
    setInfo(null);
  };

  // Replace preview (dry run)
  const handleReplacePreview = async () => {
    if (!replaceQuery.trim()) return;
    setReplacing(true);
    setLocalError(null);
    try {
      const res = await replaceCache(projectId, replaceQuery.trim(), replaceWith, replaceField, true);
      setReplacePreview(res.file_details);
      setReplacePreviewTotal(res.total_matches);
    } catch (err) {
      setLocalError(normalizeError(err, t('替换预览失败')));
    } finally {
      setReplacing(false);
    }
  };

  // Replace execute
  const handleReplaceExecute = async () => {
    if (!replaceQuery.trim()) return;
    if (!confirm(t('确定要在 {0} 处将「{1}」替换为「{2}」吗？此操作不可撤销。', replacePreviewTotal, replaceQuery, replaceWith))) {
      return;
    }
    setReplacing(true);
    setLocalError(null);
    try {
      const res = await replaceCache(projectId, replaceQuery.trim(), replaceWith, replaceField, false);
      setReplacePreview(null);
      setReplacePreviewTotal(0);
      setShowReplace(false);
      setReplaceQuery('');
      setReplaceWith('');
      setInfo(t('已替换 {0} 处（涉及 {1} 个文件），请保存后生效', res.total_matches, res.total_files));
      // 将后端返回的修改后 entries 存入 entriesMap，并标记所有受影响文件为 dirty
      const affectedFiles: string[] = [];
      for (const fd of res.file_details) {
        if (fd.entries) {
          entriesMapRef.current.set(fd.filename, fd.entries);
          affectedFiles.push(fd.filename);
        }
      }
      if (affectedFiles.length > 0) {
        setDirtyFiles((prev) => {
          const next = new Set(prev);
          for (const f of affectedFiles) next.add(f);
          return next;
        });
      }
      // 如果当前文件被替换，刷新显示
      if (selectedFile && affectedFiles.includes(selectedFile)) {
        const modifiedEntries = entriesMapRef.current.get(selectedFile);
        if (modifiedEntries) setEntries(modifiedEntries);
      }
      // Refresh search if query was set
      if (searchQuery.trim()) {
        await runGlobalSearch();
      }
    } catch (err) {
      setLocalError(normalizeError(err, t('全局替换失败')));
    } finally {
      setReplacing(false);
    }
  };

  if (loading && cacheFiles.length === 0) {
    return (
      <div className="project-cache-page" style={cacheBrowserFontStyle}>
        <PageHeader className="project-cache-page__header" title={t('缓存与问题')} />
        <LoadingState title={t('加载缓存列表中…')} description={t('正在读取项目缓存文件。')} />
      </div>
    );
  }
  return (
    <div className="project-cache-page" style={cacheBrowserFontStyle}>
      <PageHeader
        className="project-cache-page__header"
        title={t('缓存与问题')}
        description={t('在这里可以浏览翻译问题、手动润色，或通过删除缓存句触发部分重翻。最终结果将基于这些缓存来构建。')}
        actions={cacheDir ? (
          <Button variant="secondary" onClick={() => void invoke('open_folder', { path: cacheDir })} title={cacheDir}>
            {t('📂 打开缓存文件夹')}
          </Button>
        ) : null}
        status={
          <>
            {error && <InlineFeedback tone="error" title={t('加载缓存失败')} description={error} />}
            {localError && <InlineFeedback tone="error" title={t('操作失败')} description={localError} />}
            {info && <InlineFeedback className="inline-alert--floating" tone="success" title={t('操作成功')} description={info} onDismiss={() => setInfo(null)} />}
          </>
        }
      />

      <div
        className={`cache-layout${resizing ? ' cache-layout--resizing' : ''}`}
        ref={layoutRef}
      >
        <aside className="cache-layout__sidebar" style={{ width: sidebarWidth }}>
          {/* Tab bar */}
          <div className="cache-sidebar-tabs">
            <button
              type="button"
              className={`cache-sidebar-tab ${sidebarTab === 'files' ? 'cache-sidebar-tab--active' : ''}`}
              onClick={() => setSidebarTab('files')}
            >
              {t('文件')}{dirtyFiles.size > 0 ? <span className="cache-sidebar-tab__badge">{dirtyFiles.size}</span> : ''}
            </button>
            <button
              type="button"
              className={`cache-sidebar-tab ${sidebarTab === 'search' ? 'cache-sidebar-tab--active' : ''}`}
              onClick={() => setSidebarTab('search')}
            >
              {t('搜索')}
            </button>
            <button
              type="button"
              className={`cache-sidebar-tab ${sidebarTab === 'problems' ? 'cache-sidebar-tab--active' : ''}`}
              onClick={() => { setSidebarTab('problems'); void loadProblems(); }}
            >
              {t('问题')}{problems.length > 0 ? <span className="cache-sidebar-tab__badge">{problems.length}</span> : ''}
            </button>
            <button
              type="button"
              className={`cache-sidebar-tab ${sidebarTab === 'scan' ? 'cache-sidebar-tab--active' : ''}`}
              onClick={() => setSidebarTab('scan')}
            >
              {t('掃描')}{scanRunning ? <span className="cache-sidebar-tab__badge cache-sidebar-tab__badge--busy">…</span> : ''}
            </button>
          </div>

          {/* Tab: Files */}
          {sidebarTab === 'files' && (
            <div className="cache-sidebar-tab-content">
              <div className="cache-layout__sidebar-header">
                <h3>{t('缓存文件')}</h3>
                <div className="cache-layout__sidebar-header-actions">
                  {dirtyFiles.size > 0 && (
                    <Button
                      type="button"
                      variant="primary"
                      className="cache-file-save-all"
                      onClick={() => void handleSaveAll()}
                      disabled={savingAll}
                      title={t('保存 {0} 个有修改的文件', dirtyFiles.size)}
                    >
                      {savingAll ? '⏳' : t('💾 全部保存 ({0})', dirtyFiles.size)}
                    </Button>
                  )}
                  <button
                    type="button"
                    className={`icon-btn icon-btn--refresh${refreshingFiles ? ' icon-btn--spinning' : ''}`}
                    onClick={() => void loadCacheFiles()}
                    disabled={refreshingFiles}
                    title={t('刷新缓存文件列表')}
                    aria-label={t('刷新缓存文件列表')}
                  >
                    <svg viewBox="0 0 16 16" width="15" height="15" fill="none">
                      <path d="M13.5 8a5.5 5.5 0 11-1.4-3.6" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
                      <path d="M12 2v3.5H8.5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>
                  </button>
                </div>
              </div>
              {selectedFiles.size > 0 && (
                <div className="cache-file-list__selection-bar">
                  <span className="cache-file-list__selection-count">{t('已选择 {0} 个文件', selectedFiles.size)}</span>
                  <div className="cache-file-list__selection-actions">
                    <button
                      type="button"
                      className="cache-file-list__selection-delete"
                      onClick={() => void handleDeleteSelectedFiles(Array.from(selectedFiles))}
                    >
                      {t('删除')}
                    </button>
                    <button
                      type="button"
                      className="cache-file-list__selection-clear"
                      onClick={() => setSelectedFiles(new Set())}
                    >
                      {t('取消选择')}
                    </button>
                  </div>
                </div>
              )}
              <div
                className="cache-file-list"
                tabIndex={0}
                onKeyDown={(e) => {
                  if ((e.ctrlKey || e.metaKey) && e.key === 'a') {
                    e.preventDefault();
                    setSelectedFiles(new Set(cacheFiles.map((f) => f.name)));
                  }
                }}
              >
                {cacheFiles.map((file) => {
                  const isSelected = selectedFiles.has(file.name);
                  return (
                    <button
                      type="button"
                      key={file.name}
                      className={`cache-file-item ${selectedFile === file.name ? 'cache-file-item--active' : ''} ${dirtyFiles.has(file.name) ? 'cache-file-item--dirty' : ''} ${isSelected ? 'cache-file-item--selected' : ''}`}
                      onClick={(e) => {
                        if (e.ctrlKey || e.metaKey) {
                          // Ctrl+click: toggle selection
                          setSelectedFiles((prev) => {
                            const next = new Set(prev);
                            if (next.has(file.name)) next.delete(file.name);
                            else next.add(file.name);
                            return next;
                          });
                        } else if (e.shiftKey && selectedFile) {
                          // Shift+click: range select from active file
                          const activeIdx = cacheFiles.findIndex((f) => f.name === selectedFile);
                          const clickIdx = cacheFiles.findIndex((f) => f.name === file.name);
                          if (activeIdx >= 0 && clickIdx >= 0) {
                            const [from, to] = activeIdx < clickIdx ? [activeIdx, clickIdx] : [clickIdx, activeIdx];
                            const rangeNames = cacheFiles.slice(from, to + 1).map((f) => f.name);
                            setSelectedFiles(new Set(rangeNames));
                          }
                        } else {
                          // Normal click: select file for editing, clear multi-select
                          setSelectedFiles(new Set());
                          handleSelectFile(file.name);
                        }
                      }}
                      onContextMenu={(e) => {
                        e.preventDefault();
                        // 右键仅决定本次菜单作用目标，避免触发选择栏插入导致菜单视觉错位
                        const targetFiles = isSelected ? Array.from(selectedFiles) : [file.name];
                        setContextMenu({
                          x: e.clientX,
                          y: e.clientY,
                          filenames: targetFiles,
                          showDelete: true,
                        });
                      }}
                    >
                      <span className="cache-file-item__name">
                        {dirtyFiles.has(file.name) && <span className="cache-file-item__dot" title={t('有未保存修改')} />}
                        {file.name}
                      </span>
                      <span className="cache-file-item__size">{file.entry_count != null ? t('{0} 行', file.entry_count) : formatSize(file.size)}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {/* Tab: Search */}
          {sidebarTab === 'search' && (
            <div className="cache-search-panel">
              <div className="cache-search-input-group">
                <input
                  type="text"
                  className="cache-search cache-search--global"
                  placeholder={t('搜索内容…')}
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                />
                <CustomSelect
                  className="cache-search-field"
                  value={searchField}
                  onChange={(e) => setSearchField(e.target.value as CacheSearchField)}
                >
                  <option value="all">{t('全部')}</option>
                  <option value="src">{t('仅原文')}</option>
                  <option value="dst">{t('仅译文')}</option>
                  <option value="problem">{t('仅问题')}</option>
                </CustomSelect>
              </div>

              {/* Replace toggle + Search results summary */}
              <div className="cache-search-meta">
                <button
                  type="button"
                  className="cache-replace-toggle__btn"
                  onClick={() => { setShowReplace(!showReplace); setReplaceQuery(searchQuery); }}
                  title={showReplace ? t('隐藏替换') : t('显示替换')}
                >
                  {showReplace ? t('▾ 替换') : t('▸ 替换')}
                </button>
                {searching && <span className="cache-search-status">{t('搜索中…')}</span>}
                {!searching && searchQuery.trim() && (
                  <span className="cache-search-status">
                    {searchTotal > 0 ? t('{0} 条结果', searchTotal) : t('无匹配结果')}
                  </span>
                )}
              </div>
              {showReplace && (
                <div className="cache-replace-group">
                  <input
                    type="text"
                    className="cache-search cache-search--replace"
                    placeholder={t('搜索内容…')}
                    value={replaceQuery}
                    onChange={(e) => setReplaceQuery(e.target.value)}
                  />
                  <input
                    type="text"
                    className="cache-search cache-search--replace"
                    placeholder={t('替换为…')}
                    value={replaceWith}
                    onChange={(e) => setReplaceWith(e.target.value)}
                  />
                  <CustomSelect
                    className="cache-search-field"
                    value={replaceField}
                    onChange={(e) => setReplaceField(e.target.value as CacheReplaceField)}
                  >
                    <option value="dst">{t('译文')}</option>
                    <option value="src">{t('原文')}</option>
                    <option value="all">{t('全部')}</option>
                  </CustomSelect>
                  <div className="cache-replace-actions">
                    <Button
                      variant="secondary"
                      disabled={replacing || !replaceQuery.trim()}
                      onClick={() => void handleReplacePreview()}
                    >
                      {t('预览')}
                    </Button>
                    <Button
                      variant="primary"
                      disabled={replacing || !replaceQuery.trim() || replacePreviewTotal === 0}
                      onClick={() => void handleReplaceExecute()}
                    >
                      {replacing ? t('替换中…') : t('替换')}
                    </Button>
                  </div>
                  {replacePreview !== null && (
                    <div className="cache-replace-preview">
                      <div className="cache-replace-preview__summary">
                        {t('共 {0} 处匹配，{1} 个文件', replacePreviewTotal, replacePreview.length)}
                      </div>
                      {replacePreview.map((fd) => (
                        <div key={fd.filename} className="cache-replace-preview__file">
                          <span className="cache-replace-preview__filename">{fd.filename}</span>
                          <span className="cache-replace-preview__count">{t('{0} 处', fd.matches)}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* Search results list */}
              <div
                className="cache-search-results"
                ref={searchResultsRef}
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'ArrowDown') {
                    e.preventDefault();
                    setSelectedSearchIdx((i) => {
                      const next = Math.min(i + 1, searchResults.length - 1);
                      if (next >= 0 && next !== i) {
                        handleJumpToFile(searchResults[next].filename, searchResults[next].index, searchResults[next].post_src);
                      }
                      return next;
                    });
                  } else if (e.key === 'ArrowUp') {
                    e.preventDefault();
                    setSelectedSearchIdx((i) => {
                      const next = Math.max(i - 1, 0);
                      if (next !== i) {
                        handleJumpToFile(searchResults[next].filename, searchResults[next].index, searchResults[next].post_src);
                      }
                      return next;
                    });
                  }
                }}
              >
                {searchResults.map((r, idx) => (
                  <SearchResultCard
                    key={`${r.filename}-${r.index}`}
                    result={r}
                    query={searchQuery.trim()}
                    onJumpToFile={handleJumpToFile}
                    nameDict={nameDict}
                    selected={idx === selectedSearchIdx}
                    onSelect={() => setSelectedSearchIdx(idx)}
                    onContextMenu={(e) => {
                      setContextMenu({
                        x: e.clientX,
                        y: e.clientY,
                        filenames: [r.filename],
                        showDelete: false,
                      });
                    }}
                    idx={idx}
                  />
                ))}
              </div>
            </div>
          )}

          {/* Tab: Problems */}
          {sidebarTab === 'problems' && (
            <div className="cache-problems-panel">
              <div className="cache-problems-hint">{t('点击+号加入重翻关键字')}</div>
              {loadingProblems ? (
                <div className="cache-problems-loading">{t('加载问题中…')}</div>
              ) : problems.length === 0 ? (
                <div className="cache-problems-empty">{t('暂未发现问题')}</div>
              ) : (
                <div className="cache-problems-groups">
                  {problemStats.map(([type, items]) => (
                    <div key={type} className="cache-problems-group">
                      <div
                        className="cache-problems-group__header"
                        onClick={() => handleProblemClick(type)}
                        title={t('点击搜索「{0}」类型问题', t(type))}
                      >
                        <span className="cache-problems-group__summary">
                          <span className="cache-problems-group__type">{t(type)}</span>
                        </span>
                        <span className="cache-problems-group__count">{items.length}</span>
                        <div className="cache-problems-group__ai-actions">
                          <button
                            type="button"
                            className="cache-problems-group__ai"
                            disabled={aiReviewLoading}
                            onClick={(event) => {
                              event.stopPropagation();
                              void handleAIReview(items, 'repair');
                            }}
                            title={t('使用 AI Assist 審查並修正這類問題')}
                          >
                            {aiReviewLoading ? '…' : t('AI 校對')}
                          </button>
                          <button
                            type="button"
                            className="cache-problems-group__ai cache-problems-group__ai--pre"
                            disabled={aiReviewLoading}
                            onClick={(event) => {
                              event.stopPropagation();
                              void handleAIReview(items, 'preprocess');
                            }}
                            title={t('使用 AI Assist 產生譯前來源 override')}
                          >
                            {t('AI 譯前')}
                          </button>
                        </div>
                        <button
                          type="button"
                          className={`cache-problems-group__retransl${retranslEditor?.type === type ? ' cache-problems-group__retransl--active' : ''}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            const rect = (e.currentTarget as HTMLButtonElement).getBoundingClientRect();
                            const anchor = {
                              top: rect.top + rect.height / 2,
                              left: rect.right + 10 };
                            setRetranslEditor((cur) => (cur && cur.type === type ? null : { type, draft: type, anchor }));
                          }}
                          title={t('编辑并加入重翻关键字')}
                          aria-label={t('编辑并加入「{0}」到重翻关键字', type)}
                          aria-expanded={retranslEditor?.type === type}
                        >
                          +
                        </button>
                        {retranslEditor?.type === type && createPortal((
                          <div
                            ref={retranslPopoverRef}
                            className="retransl-popover"
                            role="dialog"
                            aria-label={t('编辑重翻关键字')}
                            onClick={(e) => e.stopPropagation()}
                            style={{ top: retranslEditor.anchor.top, left: retranslEditor.anchor.left }}
                          >
                            <div className="retransl-popover__arrow" aria-hidden="true" />
                            <label className="retransl-popover__label">{t('加入重翻关键字')}</label>
                            <input
                              ref={retranslInputRef}
                              type="text"
                              className="retransl-popover__input"
                              value={retranslEditor.draft}
                              onChange={(e) => setRetranslEditor((cur) => (cur ? { ...cur, draft: e.target.value } : cur))}
                              onKeyDown={(e) => {
                                if (e.key === 'Enter') {
                                  e.preventDefault();
                                  const kw = retranslEditor.draft.trim();
                                  if (!kw) return;
                                  setRetranslEditor(null);
                                  void handleAddToRetranslKey(kw);
                                } else if (e.key === 'Escape') {
                                  e.preventDefault();
                                  setRetranslEditor(null);
                                }
                              }}
                              placeholder={t('关键字')}
                              autoFocus
                            />
                            <div className="retransl-popover__actions">
                              <button
                                type="button"
                                className="retransl-popover__btn retransl-popover__btn--ghost"
                                onClick={() => setRetranslEditor(null)}
                              >
                                {t('取消')}
                              </button>
                              <button
                                type="button"
                                className="retransl-popover__btn retransl-popover__btn--primary"
                                disabled={!retranslEditor.draft.trim()}
                                onClick={() => {
                                  const kw = retranslEditor.draft.trim();
                                  if (!kw) return;
                                  setRetranslEditor(null);
                                  void handleAddToRetranslKey(kw);
                                }}
                              >
                                {t('加入')}
                              </button>
                            </div>
                          </div>
                        ), document.body)}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Tab: 文本掃描（分級＋語彙候補） */}
          {sidebarTab === 'scan' && (
            <div className="cache-scan-panel">
              <div className="cache-scan-panel__hint">
                {t('用 AI Assist 後端逐窗掃描原文：分級寫入分級表，語彙候補供入典參考。')}
              </div>
              <div className="cache-scan-mode">
                <button
                  type="button"
                  className={`cache-scan-mode__btn ${scanMode === 'rating_vocab' ? 'cache-scan-mode__btn--active' : ''}`}
                  onClick={() => setScanMode('rating_vocab')}
                >
                  {t('分級＋語彙')}
                </button>
                <button
                  type="button"
                  className={`cache-scan-mode__btn ${scanMode === 'entity_terms' ? 'cache-scan-mode__btn--active' : ''}`}
                  onClick={() => setScanMode('entity_terms')}
                  title={t('抽取人名、地名、組織與特殊物品候補（空專案第 0 段用）')}
                >
                  {t('實體詞')}
                </button>
              </div>
              <div className="cache-scan-panel__actions">
                <Button
                  variant="primary"
                  disabled={scanBusy || scanRunning}
                  onClick={() => void handleScanStart()}
                >
                  {t('掃描全部')}
                </Button>
                <Button
                  disabled={scanBusy || scanRunning || !selectedFile}
                  onClick={() => selectedFile && void handleScanStart([selectedFile])}
                >
                  {t('掃描目前檔案')}
                </Button>
                {scanRunning && (
                  <Button disabled={scanBusy} onClick={() => void handleScanStop()}>
                    {t('停止')}
                  </Button>
                )}
              </div>

              {scanStatus && scanStatus.status !== 'idle' && (
                <div className="cache-scan-panel__status">
                  <div className="cache-scan-panel__status-line">
                    <span>
                      {scanStatus.status === 'running' || scanStatus.status === 'pending'
                        ? t('掃描中 {0} / {1} 窗', scanStatus.done_windows ?? 0, scanStatus.total_windows ?? 0)
                        : scanStatus.status === 'completed'
                          ? t('掃描完成')
                          : scanStatus.status === 'stopped'
                            ? t('已停止（結果保留）')
                            : t('掃描失敗')}
                    </span>
                    {scanStatus.model && <span className="cache-scan-panel__model">{scanStatus.provider} · {scanStatus.model}</span>}
                  </div>
                  {scanRunning && (
                    <>
                      <div className="cache-scan-progress">
                        <div
                          className="cache-scan-progress__bar"
                          style={{ width: `${Math.round(((scanStatus.done_windows ?? 0) / Math.max(scanStatus.total_windows ?? 1, 1)) * 100)}%` }}
                        />
                      </div>
                      <div className="cache-scan-panel__status-detail">
                        {scanStatus.current_file || ''}
                        {(scanStatus.failed_windows ?? 0) > 0 && ` · ${t('失敗 {0} 窗', scanStatus.failed_windows ?? 0)}`}
                      </div>
                    </>
                  )}
                  {scanStatus.status === 'failed' && scanStatus.error && (
                    <div className="cache-scan-panel__error">{scanStatus.error}</div>
                  )}
                </div>
              )}

              {scanRatingStats.totalLines > 0 && (
                <div className="cache-scan-panel__summary">
                  {t('分級：R {0} 行 / 共 {1} 行', scanRatingStats.rLines, scanRatingStats.totalLines)}
                  {scanResults?.ratingsMeta.updated_at && (
                    <span className="cache-scan-panel__stamp">{scanResults.ratingsMeta.updated_at}</span>
                  )}
                </div>
              )}

              {scanResults && scanResults.terms.length > 0 && (
                <>
                  <div className="cache-scan-panel__terms-header">
                    <h4>{t('語彙候補 ({0})', scanResults.terms.length)}</h4>
                    <button
                      type="button"
                      className="cache-scan-panel__copy"
                      onClick={() => {
                        const text = scanResults.terms
                          .filter((item) => !item.in_dict)
                          .map((item) => item.term)
                          .join('\n');
                        void navigator.clipboard.writeText(text);
                        setInfo(t('已複製未入典語彙'));
                      }}
                      title={t('複製所有未入典語彙')}
                    >
                      {t('複製未入典')}
                    </button>
                  </div>
                  <div className="cache-scan-terms">
                    {scanResults.terms.map((item) => {
                      const example = item.examples[0];
                      return (
                        <button
                          type="button"
                          key={item.term}
                          className="cache-scan-term"
                          onClick={() => {
                            if (!example) return;
                            const target = cacheFiles.find((f) => fileStem(f.name) === fileStem(example.filename));
                            if (target) handleJumpToFile(target.name, example.index);
                          }}
                          title={example ? t('跳转到 {0} #{1}', example.filename, example.index) : item.term}
                        >
                          <span className="cache-scan-term__text">{item.term}</span>
                          <span className="cache-scan-term__count">×{item.count}</span>
                          {item.in_dict && <span className="cache-scan-term__dict">{t('已入典')}</span>}
                        </button>
                      );
                    })}
                  </div>
                </>
              )}

              {scanResults && scanResults.entities.length > 0 && (
                <>
                  <div className="cache-scan-panel__terms-header">
                    <h4>{t('實體詞候補 ({0})', scanResults.entities.length)}</h4>
                    <button
                      type="button"
                      className="cache-scan-panel__copy"
                      onClick={() => {
                        const text = scanResults.entities
                          .filter((item) => !item.in_dict)
                          .map((item) => item.term)
                          .join('\n');
                        void navigator.clipboard.writeText(text);
                        setInfo(t('已複製未入典語彙'));
                      }}
                      title={t('複製所有未入典語彙')}
                    >
                      {t('複製未入典')}
                    </button>
                  </div>
                  <div className="cache-scan-terms">
                    {scanResults.entities.map((item) => {
                      const example = item.examples[0];
                      return (
                        <button
                          type="button"
                          key={`ent-${item.canonical}`}
                          className="cache-scan-term"
                          onClick={() => {
                            if (!example) return;
                            const target = cacheFiles.find((f) => fileStem(f.name) === fileStem(example.filename));
                            if (target) handleJumpToFile(target.name, example.index);
                          }}
                          title={example ? t('跳转到 {0} #{1}', example.filename, example.index) : item.term}
                        >
                          {item.type && (
                            <span className={`cache-scan-term__type cache-scan-term__type--${item.type}`}>
                              {item.type === 'person' ? t('人') : item.type === 'location' ? t('地') : item.type === 'organization' ? t('組') : t('物')}
                            </span>
                          )}
                          <span className="cache-scan-term__text">{item.term}</span>
                          <span className="cache-scan-term__count">×{item.count}</span>
                          {item.in_dict && <span className="cache-scan-term__dict">{t('已入典')}</span>}
                        </button>
                      );
                    })}
                  </div>
                </>
              )}

              {!scanRunning && (!scanResults || (scanResults.terms.length === 0 && scanResults.entities.length === 0 && scanRatingStats.totalLines === 0)) && (
                <div className="cache-scan-panel__empty">{t('尚未掃描。需在配置的 AI Assist 區塊啟用並設定後端。')}</div>
              )}
            </div>
          )}
        </aside>

        <div
          className={`cache-layout__resizer${resizing ? ' cache-layout__resizer--dragging' : ''}`}
          onPointerDown={handleResizerPointerDown}
          role="separator"
          aria-orientation="vertical"
          aria-label={t('调整文件列表宽度')}
        />

        <div className="cache-layout__main">
          {selectedFile ? (
            <Panel
              title={selectedFile}
              description={t('{0} 句 · {1} 已翻译 · {2} 有问题', total, translated, withProblems)}
              actions={(
                <div className="cache-panel-actions">
                  <Button onClick={() => void handleSave()} disabled={saving || !dirty}>
                    {saving ? t('保存中…') : t('保存')}
                  </Button>
                </div>
              )}
            >
              <div className="cache-toolbar">
                <input
                  type="text"
                  placeholder={t('搜索原文或译文…')}
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                  className="cache-search"
                />
                <label className="cache-filter">
                  <input
                    type="checkbox"
                    checked={filterProblems}
                    onChange={(e) => setFilterProblems(e.target.checked)}
                  />
                  {t('只看问题句')}
                </label>
              </div>

              <div className="cache-card-list-wrapper">
                {loadingEntries && (
                  <div className="cache-card-list-loading">
                    <strong>{t('加载中…')}</strong>
                  </div>
                )}
                <div
                  ref={listRef}
                  onScroll={rememberCurrentScrollPosition}
                  className={`cache-card-list ${loadingEntries ? 'cache-card-list--loading' : ''} ${listEntering ? 'cache-card-list--entering' : ''}`}
                >
                  {filteredEntries.map((entry) => (
                    <CacheEntryCard
                      key={`${selectedFile}-${entry.index}`}
                      entry={entry}
                      filename={selectedFile}
                      projectId={projectId}
                      onEntryChange={handleEntryChange}
                      onDelete={handleDelete}
                      highlightQuery={searchTerm || searchQuery}
                      nameDict={nameDict}
                      rating={ratingsByStem.get(fileStem(selectedFile))?.[String(entry.index)]}
                    />
                  ))}
                  {filteredEntries.length === 0 && !loadingEntries && (
                    <EmptyState title={t('无匹配条目')} description={t('尝试更换搜索关键词。')} />
                  )}
                </div>
              </div>
            </Panel>
          ) : (
            <EmptyState className="cache-layout__empty" title={t('选择一个缓存文件')} description={t('从左侧选择缓存文件查看翻译内容，或使用全局搜索。')} />
          )}
        </div>
      </div>
      {aiReview && createPortal((
        <div
          className="ai-assist-modal__backdrop"
          role="presentation"
          onMouseDown={() => { if (!aiApplying) setAIReview(null); }}
        >
          <section
            className="ai-assist-modal"
            role="dialog"
            aria-modal="true"
            aria-label="AI Assist"
            onMouseDown={(event) => event.stopPropagation()}
          >
            <header className="ai-assist-modal__header">
              <div>
                <h2>AI Assist · {aiReview.mode === 'repair' ? t('問題修正') : t('譯前分析')}</h2>
                <p>{aiReview.provider} · {aiReview.model} · {aiReview.reasoningEffort}</p>
              </div>
              <button type="button" className="ai-assist-modal__close" disabled={aiApplying} onClick={() => setAIReview(null)}>✕</button>
            </header>
            <div className="ai-assist-modal__list">
              {aiReview.proposals.map((proposal: AIAssistProposal) => {
                const selectable = proposal.action === 'replace' && proposal.validationErrors.length === 0;
                return (
                  <article key={`${proposal.filename}:${proposal.index}`} className={`ai-assist-proposal ai-assist-proposal--${proposal.action}`}>
                    <div className="ai-assist-proposal__meta">
                      <label>
                        <input
                          type="checkbox"
                          disabled={!selectable || aiApplying}
                          checked={selectedAIProposals.has(proposal.selectionId)}
                          onChange={(event) => {
                            setSelectedAIProposals((current) => {
                              const next = new Set(current);
                              if (event.target.checked) next.add(proposal.selectionId);
                              else next.delete(proposal.selectionId);
                              return next;
                            });
                          }}
                        />
                        {proposal.filename} #{proposal.index}
                      </label>
                      <span>{proposal.action === 'replace' ? t('建議替換') : proposal.action === 'keep' ? t('維持原文') : t('需要人工確認')}</span>
                    </div>
                    <div className="ai-assist-proposal__source"><strong>{t('來源')}</strong>{escapeControlChars(proposal.sourceText)}</div>
                    <div className="ai-assist-proposal__compare">
                      <div><strong>{t('目前')}</strong><p>{escapeControlChars(proposal.originalText)}</p></div>
                      <div><strong>{t('建議')}</strong><p>{escapeControlChars(proposal.suggestedText || '—')}</p></div>
                    </div>
                    <p className="ai-assist-proposal__reason">{proposal.reason}</p>
                    {proposal.validationErrors.length > 0 && (
                      <p className="ai-assist-proposal__validation">{proposal.validationErrors.join('；')}</p>
                    )}
                  </article>
                );
              })}
            </div>
            <footer className="ai-assist-modal__footer">
              <span>{t('已選 {0} / {1}', selectedAIProposals.size, aiReview.proposals.length)}</span>
              <div>
                <Button variant="secondary" disabled={aiApplying} onClick={() => setAIReview(null)}>{t('取消')}</Button>
                <Button disabled={aiApplying || selectedAIProposals.size === 0} onClick={() => void handleApplyAIReview()}>
                  {aiApplying ? t('套用中…') : aiReview.mode === 'repair' ? t('套用為校對譯文') : t('儲存譯前 override')}
                </Button>
              </div>
            </footer>
          </section>
        </div>
      ), document.body)}
      {contextMenu && createPortal(
        <div
          ref={contextMenuRef}
          className="cache-context-menu"
          style={{ top: contextMenu.y, left: contextMenu.x }}
          onClick={(e) => e.stopPropagation()}
        >
          <button
            type="button"
            className="cache-context-menu__item"
            onClick={() => {
              const filenames = contextMenu.filenames;
              setContextMenu(null);
              void handleRevealCacheFiles(filenames);
            }}
          >
            <span className="cache-context-menu__icon" aria-hidden="true">📂</span>
            <span className="cache-context-menu__label">{t('在文件管理器中浏览')}</span>
          </button>
          {contextMenu.showDelete && (
            <button
              type="button"
              className="cache-context-menu__item cache-context-menu__item--danger"
              onClick={() => {
                const files = contextMenu.filenames;
                setContextMenu(null);
                void handleDeleteSelectedFiles(files);
              }}
            >
              <span className="cache-context-menu__icon" aria-hidden="true">🗑</span>
              <span className="cache-context-menu__label">
                {t('删除')}{contextMenu.filenames.length > 1 ? t(' ({0} 个文件)', contextMenu.filenames.length) : ''}
              </span>
            </button>
          )}
        </div>,
        document.body,
      )}
    </div>
  );
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes}B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)}KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)}MB`;
}
