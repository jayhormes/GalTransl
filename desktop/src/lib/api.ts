import { invoke } from '@tauri-apps/api/core';
import { t } from './i18n';

const DEFAULT_BACKEND_URL = 'http://127.0.0.1:12333';
let runtimeBackendBaseUrl: string | null = null;

export type ConnectionPhase = 'connecting' | 'online' | 'offline';

export type JobStatus = 'pending' | 'running' | 'completed' | 'failed' | 'cancelled';

export type TranslatorOption = {
  description: string;
  name: string;
};

export type Job = {
  config_file_name: string;
  created_at: string;
  error: string;
  finished_at: string;
  job_id: string;
  project_dir: string;
  started_at: string;
  status: JobStatus;
  success: boolean;
  translator: string;
  gendic_added_entries?: number;
  gendic_duplicated_entries?: number;
};

export type PromptTemplateOverride = {
  system_prompt?: string;
  user_prompt?: string;
};

export type SubmitJobPayload = {
  config_file_name: string;
  project_dir: string;
  translator: string;
  backend_profile?: string;
  backend_profile_data?: Record<string, unknown>;
  prompt_template_overrides?: Record<string, PromptTemplateOverride>;
};

type TranslatorsResponse = {
  translators: TranslatorOption[];
};

type JobsResponse = {
  jobs: Job[];
};

type ErrorResponse = {
  error?: string;
};

type ProjectConfigTemplateResponse = {
  content: string;
};

// ---- Project API types ----

export type ProjectConfigResponse = {
  config: Record<string, unknown>;
  project_dir: string;
  config_file_name: string;
};

export type ProjectConfigUpdatePayload = {
  config: Record<string, unknown>;
  config_file_name: string;
};

export type FileEntry = {
  name: string;
  is_file: boolean;
  size: number;
  modified: string;
  entry_count?: number;
};

export type ProjectFilesResponse = {
  project_dir: string;
  input_dir: string;
  output_dir: string;
  cache_dir: string;
  input_files: FileEntry[];
  output_files: FileEntry[];
  cache_files: FileEntry[];
};

export type CacheFileResponse = {
  project_dir: string;
  filename: string;
  entries: CacheEntry[];
};

export type CacheEntry = {
  index: number;
  name: string | string[];
  pre_src: string;
  post_src: string;
  pre_dst: string;
  proofread_dst?: string;
  trans_by?: string;
  proofread_by?: string;
  problem?: string;
  trans_conf?: number;
  doub_content?: string;
  unknown_proper_noun?: string;
  // 旧key名兼容字段（读取旧缓存时可能存在）
  pre_jp?: string;
  post_jp?: string;
  pre_zh?: string;
  proofread_zh?: string;
  post_zh_preview?: string;
  post_dst_preview?: string;
};

export type CacheSearchField = 'all' | 'src' | 'dst' | 'problem';

export type CacheSearchResult = {
  filename: string;
  index: number;
  speaker: string | string[];
  post_src: string;
  pre_dst: string;
  post_dst_preview?: string;
  match_src: boolean;
  match_dst: boolean;
  match_problem: boolean;
  problem: string;
  trans_by: string;
};

export type CacheSearchResponse = {
  results: CacheSearchResult[];
  total: number;
};

export type CacheReplaceField = 'src' | 'dst' | 'all';

export type CacheReplaceFileDetail = {
  filename: string;
  matches: number;
  entries?: CacheEntry[];
};

export type CacheReplaceResponse = {
  success: boolean;
  total_matches: number;
  total_files: number;
  dry_run: boolean;
  file_details: CacheReplaceFileDetail[];
};

export type FileProgress = {
  filename: string;
  total: number;
  translated: number;
  problems: number;
  failed: number;
};

export type ProjectProgressResponse = {
  project_dir: string;
  total: number;
  translated: number;
  problems: number;
  failed: number;
  files: FileProgress[];
};

export type RuntimeJob = {
  job_id: string;
  status: JobStatus;
  translator: string;
  created_at: string;
  started_at: string;
  finished_at: string;
  error?: string;
  gendic_added_entries?: number;
  gendic_duplicated_entries?: number;
};

export type ProjectRuntimeSummary = {
  total: number;
  translated: number;
  problems: number;
  failed: number;
  percent: number;
  workers_active: number;
  workers_configured: number;
  translation_speed_lpm: number;
  eta_seconds: number | null;
  updated_at: string;
};

export type ProjectRuntimeErrorEntry = {
  id: string;
  ts: string;
  kind: string;
  level: string;
  message: string;
  filename: string;
  index_range: string;
  retry_count: number | null;
  model: string;
  sleep_seconds: number | null;
};

export type ProjectRuntimeSuccessEntry = {
  id: string;
  ts: string;
  filename: string;
  index: number;
  speaker: string | string[] | null;
  source_preview: string;
  translation_preview: string;
  trans_by: string;
};

export type ProjectRetranslStatEntry = {
  key: string;
  count: number;
};

export type ProjectRuntimeResponse = {
  project_dir: string;
  job: RuntimeJob | null;
  summary: ProjectRuntimeSummary;
  stage: string;
  current_file: string;
  recent_errors: ProjectRuntimeErrorEntry[];
  recent_successes: ProjectRuntimeSuccessEntry[];
  retransl_stats: ProjectRetranslStatEntry[];
  files: FileProgress[];
};

export type StopProjectResponse = {
  success: boolean;
  project_dir: string;
  job_id: string;
  status: JobStatus;
  message: string;
};

export type DictFileContent = {
  path: string;
  lines: string[];
  count: number;
  mtime?: number | null;
  error?: string;
};

export type ProjectDictionaryResponse = {
  project_dir: string;
  default_dict_folder: string;
  pre_dict_files: string[];
  gpt_dict_files: string[];
  post_dict_files: string[];
  dict_contents: Record<string, DictFileContent>;
};

export type DictionaryCategory = 'pre' | 'gpt' | 'post';

export type ProjectDictionaryManagerResponse = {
  project_dir: string;
  config_file_name: string;
  pre_dict_files: string[];
  gpt_dict_files: string[];
  post_dict_files: string[];
  dict_contents: Record<string, DictFileContent>;
};

export type CommonDictionaryManagerResponse = {
  dict_dir: string;
  pre_dict_files: string[];
  gpt_dict_files: string[];
  post_dict_files: string[];
  dict_contents: Record<string, DictFileContent>;
};

export type ProblemEntry = {
  filename: string;
  index: number;
  speaker: string | string[];
  post_src: string;
  pre_dst: string;
  proofread_dst?: string;
  post_dst_preview?: string;
  problem: string;
  trans_by: string;
  // 旧key名兼容
  post_jp?: string;
  pre_zh?: string;
};

export type ProjectProblemsResponse = {
  project_dir: string;
  problems: ProblemEntry[];
  total: number;
};

export type AIAssistMode = 'repair' | 'preprocess';

export type AIAssistSelection = {
  filename: string;
  index: number;
};

export type AIAssistProposal = {
  selectionId: number;
  mode: AIAssistMode;
  filename: string;
  index: number;
  speaker: string | string[];
  problem: string;
  sourceText: string;
  originalText: string;
  suggestedText: string;
  action: 'keep' | 'replace' | 'human_review';
  issueCodes: string[];
  reason: string;
  validationErrors: string[];
  reviewHash: string;
  preprocessKey: string;
};

export type AIAssistReviewResponse = {
  provider: string;
  model: string;
  reasoningEffort: string;
  mode: AIAssistMode;
  proposals: AIAssistProposal[];
};

export type AIAssistApplyResponse = {
  success: boolean;
  mode: AIAssistMode;
  applied: Array<{ filename: string; index: number }>;
  skipped: Array<{ reason: string }>;
  updatedFiles?: string[];
  overrideFile?: string;
};

export type AIAssistStatus = {
  provider: string;
  available: boolean;
  model: string;
  reasoningEffort: string;
  supportedReasoningEfforts?: string[];
  account?: Record<string, unknown> | null;
  rateLimits?: Record<string, unknown> | null;
  models?: string[];
};

export type AIAssistJobStatusValue = 'idle' | 'pending' | 'running' | 'completed' | 'stopped' | 'failed';

export type AIAssistJobLog = {
  ts: string;
  level: 'info' | 'success' | 'warning' | 'error' | string;
  message: string;
};

export type AIAssistJobStatus = {
  job_id?: string;
  status: AIAssistJobStatusValue;
  stage?: string;
  current_item?: string;
  total_units?: number;
  completed_units?: number;
  unit_label?: string;
  progress_percent?: number;
  elapsed_seconds?: number;
  units_per_second?: number;
  units_per_minute?: number;
  eta_seconds?: number | null;
  stop_requested?: boolean;
  error?: string;
  started_at?: string;
  finished_at?: string;
  logs?: AIAssistJobLog[];
  provider?: string;
  model?: string;
};

export type AIScanMode = 'rating_vocab' | 'entity_terms';

export type AIScanStatus = AIAssistJobStatus & {
  mode?: AIScanMode;
  total_windows?: number;
  done_windows?: number;
  failed_windows?: number;
  r_windows?: number;
  current_file?: string;
  terms_found?: number;
};

export type AIScanEnrichStatus = AIAssistJobStatus & {
  provider?: string;
  model?: string;
  added_terms?: Array<{ term: string; target: string; note: string }>;
  skipped_terms?: string[];
};

export type AIScanTerm = {
  term: string;
  canonical: string;
  surface_forms: Record<string, number>;
  count: number;
  window_support: number;
  contained_count: number;
  files: string[];
  examples: Array<{ filename: string; index: number; start?: number; end?: number }>;
  in_dict: boolean;
};

export type AIScanEntityType = 'person' | 'location' | 'organization' | 'item';

export type AIScanEntity = AIScanTerm & {
  type: AIScanEntityType | '';
  type_votes: Record<string, number>;
};

export type AIScanResults = {
  ratings: Record<string, Record<string, 'R' | 'G'>>;
  ratingsMeta: { updated_at?: string; provider?: string; model?: string; windowLines?: number };
  terms: AIScanTerm[];
  termsMeta: { updated_at?: string; provider?: string; model?: string };
  entities: AIScanEntity[];
  entitiesMeta: { updated_at?: string; provider?: string; model?: string };
  recounted: boolean;
};

export type AIArtifactType = 'address' | 'pov' | 'route' | 'dictionary';

export type AIArtifactEvidence = {
  filename: string;
  index: number;
  text: string;
};

export type AIArtifactDraftItem = {
  id: string;
  status: 'pending' | 'human_review' | 'published';
  confidence: number;
  reason: string;
  evidence: AIArtifactEvidence[];
  value: Record<string, unknown>;
  validationErrors: string[];
  publishedAt?: string;
};

export type AIArtifactDraft = {
  version: number;
  artifact: AIArtifactType;
  label: string;
  sourceHash: string;
  createdAt: string;
  provider: string;
  model: string;
  reasoningEffort: string;
  stats: {
    totalLines: number;
    sampledLines: number;
    restrictedSkipped: number;
    loaderErrors: Array<{ filename: string; error: string }>;
  };
  items: AIArtifactDraftItem[];
};

export type AIArtifactDescriptor = {
  type: AIArtifactType;
  label: string;
  description: string;
  draft: AIArtifactDraft | null;
};

export type AIArtifactListResponse = {
  enabled?: boolean;
  artifacts: AIArtifactDescriptor[];
};

export type AIArtifactJobStatus = AIAssistJobStatus & {
  artifact?: AIArtifactType;
  artifact_label?: string;
  items_found?: number;
};

export type AIArtifactPublishResponse = {
  success: boolean;
  artifact: AIArtifactType;
  published: string[];
  skipped: Array<{ id: string; reason: string }>;
  files: string[];
  draft?: AIArtifactDraft;
};

// ---- Route Map API types ----

export type ProjectRouteMapResponse = {
  project_dir: string;
  exists: boolean;
  /** _說明：只读说明文字 */
  notes: string[];
  /** 文件归属：剧本文件名 → 路线名 */
  files: Record<string, string>;
  /** 节点剧情：路线名 → 剧情摘要 */
  plots: Record<string, string>;
  /** gt_input 下全部文件名 */
  input_files: string[];
};

export type ProjectRouteMapSavePayload = {
  files: Record<string, string>;
  plots: Record<string, string>;
  /** 不传时后端保留原 _說明 */
  notes?: string[];
};

// ---- Name Table API types ----

export type NameEntry = {
  src_name: string;
  dst_name: string;
  count: number;
};

export type NameTableResponse = {
  project_dir: string;
  source_file: string | null;
  names: NameEntry[];
};

export type NameTableGenerateResponse = {
  success: boolean;
  source_file: string;
  names: NameEntry[];
  total: number;
};

export type NameTableSaveResponse = {
  success: boolean;
  source_file: string;
  total: number;
};

export type NameDictResponse = {
  project_dir: string;
  name_dict: Record<string, string>;
};

export type ProjectLogsResponse = {
  project_dir: string;
  exists: boolean;
  total_lines?: number;
  lines: string[];
};

export type PluginInfo = {
  name: string;
  display_name: string;
  version: string;
  author: string;
  description: string;
  type: string;
  module: string;
  settings: Record<string, unknown>;
};

export type AppSettings = {
  printTranslationLogInTerminal: boolean;
};

export type ThemeMode = 'light' | 'dark' | 'system';

export type CustomBackgroundPreference = {
  imageDataUrl: string;
  imageName: string;
  opacity: number;
  surfaceOpacity: number;
};

export type PluginsResponse = {
  plugins: PluginInfo[];
};

export type ProblemTypeInfo = {
  name: string;
  description: string;
};

export type ProblemTypesResponse = {
  problem_types: ProblemTypeInfo[];
};

export type PromptTemplateInfo = {
  name: string;
  description: string;
  default_system_prompt: string;
  system_prompt: string;
  system_overridden: boolean;
  default_user_prompt: string;
  user_prompt: string;
  user_overridden: boolean;
  overridden: boolean;
};

export type PromptTemplatesResponse = {
  templates: PromptTemplateInfo[];
};

// ---- Project ID helpers ----

export function encodeProjectDir(projectDir: string): string {
  // Use base64url encoding for safe URL paths
  const bytes = new TextEncoder().encode(projectDir);
  let binary = '';
  for (const byte of bytes) {
    binary += String.fromCharCode(byte);
  }
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

export function decodeProjectDir(token: string): string {
  // Restore base64 padding and characters
  let base64 = token.replace(/-/g, '+').replace(/_/g, '/');
  while (base64.length % 4 !== 0) {
    base64 += '=';
  }
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return new TextDecoder().decode(bytes);
}

// ---- API Error ----

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

// ---- Existing API functions ----

export type VersionCheckResponse = {
  version: string;
  latest_version: string | null;
  update_available: boolean;
};

export async function fetchVersion() {
  const response = await apiRequest<{ version: string }>('/api/version');
  return response.version;
}

export async function fetchVersionCheck() {
  return apiRequest<VersionCheckResponse>('/api/version/check');
}

export async function ensureDesktopBackendReady(options?: { hideConsole?: boolean; timeoutMs?: number }) {
  if (typeof window === 'undefined' || !('__TAURI_INTERNALS__' in window) || !shouldUseManagedDesktopBackend()) {
    return null;
  }

  return invoke<string>('ensure_backend_ready', {
    hideConsole: options?.hideConsole ?? getHideBackendConsolePreference(),
    timeoutMs: options?.timeoutMs,
  });
}

export async function fetchTranslators() {
  const response = await apiRequest<TranslatorsResponse>('/api/translators');
  return response.translators;
}

export async function fetchJobs() {
  const response = await apiRequest<JobsResponse>('/api/jobs');
  return response.jobs;
}

export async function fetchJob(jobId: string) {
  return apiRequest<Job>(`/api/jobs/${jobId}`);
}

export async function submitJob(payload: SubmitJobPayload) {
  const overrides = getPromptTemplateOverridesForJob(payload.translator);
  const payloadWithOverrides = Object.keys(overrides).length > 0
    ? { ...payload, prompt_template_overrides: overrides }
    : payload;
  return apiRequest<Job>('/api/jobs', {
    body: JSON.stringify(payloadWithOverrides),
    headers: {
      'Content-Type': 'application/json',
    },
    method: 'POST',
  });
}

// ---- Project API functions ----

export async function fetchProjectConfig(projectId: string, configFileName = 'config.yaml') {
  return apiRequest<ProjectConfigResponse>(
    `/api/projects/${projectId}/config?config=${encodeURIComponent(configFileName)}`,
  );
}

export async function updateProjectConfig(projectId: string, payload: ProjectConfigUpdatePayload) {
  return apiRequest<{ success: boolean; project_dir: string; config_file_name: string }>(
    `/api/projects/${projectId}/config`,
    {
      body: JSON.stringify(payload),
      headers: {
        'Content-Type': 'application/json',
      },
      method: 'PUT',
    },
  );
}

export async function fetchProjectFiles(projectId: string) {
  return apiRequest<ProjectFilesResponse>(`/api/projects/${projectId}/files`);
}

export async function fetchProjectCache(projectId: string) {
  return apiRequest<{ project_dir: string; cache_dir: string; files: FileEntry[] }>(
    `/api/projects/${projectId}/cache`,
  );
}

export async function fetchCacheFile(projectId: string, filename: string) {
  return apiRequest<CacheFileResponse>(
    `/api/projects/${projectId}/cache/${encodeURIComponent(filename)}`,
  );
}

export async function saveCacheFile(projectId: string, filename: string, entries: CacheEntry[], configFileName?: string) {
  return apiRequest<{ success: boolean; filename: string; entries?: CacheEntry[] }>(
    `/api/projects/${projectId}/cache/save`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filename, entries, config_file_name: configFileName || 'config.yaml' }),
    },
  );
}

export async function deleteCacheEntry(projectId: string, filename: string, index: number) {
  return apiRequest<{ success: boolean; filename: string; deleted_index: number }>(
    `/api/projects/${projectId}/cache/delete-entry`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filename, index }),
    },
  );
}

export async function deleteCacheFiles(projectId: string, filenames: string[]) {
  return apiRequest<{ success: boolean; deleted_files: string[]; not_found_files: string[] }>(
    `/api/projects/${projectId}/cache/delete-file`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filenames }),
    },
  );
}

export async function searchCache(
  projectId: string,
  query: string,
  field: CacheSearchField = 'all',
  maxResults = 500,
) {
  return apiRequest<CacheSearchResponse>(
    `/api/projects/${projectId}/cache/search`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, field, max_results: maxResults }),
    },
  );
}

export async function replaceCache(
  projectId: string,
  query: string,
  replacement: string,
  field: CacheReplaceField = 'dst',
  dryRun = false,
) {
  return apiRequest<CacheReplaceResponse>(
    `/api/projects/${projectId}/cache/replace`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, replacement, field, dry_run: dryRun }),
    },
  );
}

export async function fetchProjectProgress(projectId: string) {
  return apiRequest<ProjectProgressResponse>(`/api/projects/${projectId}/progress`);
}

export async function fetchProjectRuntime(projectId: string) {
  return apiRequest<ProjectRuntimeResponse>(`/api/projects/${projectId}/runtime`);
}

export async function stopProjectTranslation(projectId: string) {
  return apiRequest<StopProjectResponse>(`/api/projects/${projectId}/stop`, {
    method: 'POST',
  });
}

export async function fetchProjectDictionary(projectId: string, configFileName = 'config.yaml') {
  return apiRequest<ProjectDictionaryResponse>(
    `/api/projects/${projectId}/dictionary?config=${encodeURIComponent(configFileName)}`,
  );
}

export async function fetchProjectDictionaryManager(projectId: string, configFileName = 'config.yaml') {
  return apiRequest<ProjectDictionaryManagerResponse>(
    `/api/projects/${projectId}/dictionary/project?config=${encodeURIComponent(configFileName)}`,
  );
}

export async function createProjectDictionaryFile(
  projectId: string,
  payload: { config_file_name: string; category: DictionaryCategory; filename: string },
) {
  return apiRequest<{ success: boolean; file_key: string; path: string }>(
    `/api/projects/${projectId}/dictionary/project/create`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(payload),
    },
  );
}

export async function saveProjectDictionaryFile(
  projectId: string,
  payload: { config_file_name: string; file_key: string; content: string },
) {
  return apiRequest<{ success: boolean; file_key: string }>(
    `/api/projects/${projectId}/dictionary/project/save`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(payload),
    },
  );
}

export async function deleteProjectDictionaryFile(
  projectId: string,
  payload: { config_file_name: string; file_key: string; delete_file?: boolean },
) {
  return apiRequest<{ success: boolean; file_key: string; deleted_file: boolean }>(
    `/api/projects/${projectId}/dictionary/project/delete`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(payload),
    },
  );
}

export async function fetchCommonDictionaryManager() {
  return apiRequest<CommonDictionaryManagerResponse>('/api/dictionaries/common');
}

export async function createCommonDictionaryFile(payload: { category: DictionaryCategory; filename: string }) {
  return apiRequest<{ success: boolean; filename: string; path: string }>(
    '/api/dictionaries/common/create',
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(payload),
    },
  );
}

export async function saveCommonDictionaryFile(payload: { filename: string; content: string }) {
  return apiRequest<{ success: boolean; filename: string }>(
    '/api/dictionaries/common/save',
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(payload),
    },
  );
}

export async function deleteCommonDictionaryFile(payload: { filename: string }) {
  return apiRequest<{ success: boolean; filename: string }>(
    '/api/dictionaries/common/delete',
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(payload),
    },
  );
}

export async function fetchProjectProblems(projectId: string) {
  return apiRequest<ProjectProblemsResponse>(`/api/projects/${projectId}/problems`);
}

export async function fetchAIAssistStatus(
  projectId: string,
  configFileName = 'config.yaml',
  profile?: AIAssistProfilePayload,
) {
  if (profile && (profile.backend_profile || profile.backend_profile_data)) {
    return apiRequest<AIAssistStatus>(`/api/projects/${projectId}/ai-assist/status`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ config_file_name: configFileName, ...profile }),
    });
  }
  return apiRequest<AIAssistStatus>(
    `/api/projects/${projectId}/ai-assist/status?config=${encodeURIComponent(configFileName)}`,
  );
}

export type AIAssistProfilePayload = {
  backend_profile?: string;
  backend_profile_data?: Record<string, unknown>;
};

const AI_ASSIST_PROFILE_KEY_PREFIX = 'galtransl-ai-assist-profile:';

/** AI Assist 後端選擇（獨立於翻譯用的選擇，per-project 記憶）。空字串＝依 AI Assist 設定。 */
export function getAIAssistProfile(projectDir: string): string {
  try {
    return localStorage.getItem(AI_ASSIST_PROFILE_KEY_PREFIX + projectDir) || '';
  } catch {
    return '';
  }
}

export function setAIAssistProfile(projectDir: string, name: string): void {
  try {
    if (name) {
      localStorage.setItem(AI_ASSIST_PROFILE_KEY_PREFIX + projectDir, name);
    } else {
      localStorage.removeItem(AI_ASSIST_PROFILE_KEY_PREFIX + projectDir);
    }
  } catch {
    // ignore storage failures
  }
}

/** 組出 AI Assist 請求要附帶的 profile payload；未選或 profile 已刪除時為空物件。 */
export function getAIAssistProfilePayload(projectDir: string): AIAssistProfilePayload {
  const name = getAIAssistProfile(projectDir);
  if (!name) {
    return {};
  }
  const profile = getBackendProfile(name);
  if (!profile) {
    return {};
  }
  return { backend_profile: name, backend_profile_data: profile };
}

export async function reviewWithAIAssist(
  projectId: string,
  payload: {
    config_file_name: string;
    mode: AIAssistMode;
    selections: AIAssistSelection[];
  } & AIAssistProfilePayload,
) {
  return apiRequest<AIAssistReviewResponse>(
    `/api/projects/${projectId}/ai-assist/review`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
  );
}

export async function applyAIAssistProposals(
  projectId: string,
  payload: {
    config_file_name: string;
    mode: AIAssistMode;
    proposals: AIAssistProposal[];
  },
) {
  return apiRequest<AIAssistApplyResponse>(
    `/api/projects/${projectId}/ai-assist/apply`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
  );
}

export async function fetchAIScanStatus(projectId: string) {
  return apiRequest<AIScanStatus>(`/api/projects/${projectId}/ai-assist/scan/status`);
}

export async function fetchAIScanResults(projectId: string, configFileName = 'config.yaml') {
  return apiRequest<AIScanResults>(
    `/api/projects/${projectId}/ai-assist/scan/results?config=${encodeURIComponent(configFileName)}`,
  );
}

export async function startAIScan(
  projectId: string,
  payload: { config_file_name: string; files?: string[]; mode?: AIScanMode } & AIAssistProfilePayload,
) {
  return apiRequest<AIScanStatus>(`/api/projects/${projectId}/ai-assist/scan/start`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function stopAIScan(projectId: string) {
  return apiRequest<AIScanStatus>(`/api/projects/${projectId}/ai-assist/scan/stop`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({}),
  });
}

export async function startAIScanEnrich(
  projectId: string,
  payload: {
    config_file_name: string;
    terms: Array<{ term: string; type?: string }>;
  } & AIAssistProfilePayload,
) {
  return apiRequest<AIScanEnrichStatus>(`/api/projects/${projectId}/ai-assist/scan/enrich/start`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function fetchAIScanEnrichStatus(projectId: string) {
  return apiRequest<AIScanEnrichStatus>(`/api/projects/${projectId}/ai-assist/scan/enrich/status`);
}

export type AIDictRefineField = 'note' | 'target';

export type AIDictRefineStatus = AIAssistJobStatus & {
  provider?: string;
  model?: string;
  dict_file?: string;
  fields?: AIDictRefineField[];
  updated_terms?: Array<{ term: string; target: string; note: string }>;
};

export async function startAIDictRefine(
  projectId: string,
  payload: {
    config_file_name: string;
    file: string;
    fields?: AIDictRefineField[];
    sources?: string[];
  } & AIAssistProfilePayload,
) {
  return apiRequest<AIDictRefineStatus>(`/api/projects/${projectId}/ai-assist/dict/refine/start`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function fetchAIDictRefineStatus(projectId: string) {
  return apiRequest<AIDictRefineStatus>(`/api/projects/${projectId}/ai-assist/dict/refine/status`);
}

export async function stopAIDictRefine(projectId: string) {
  return apiRequest<AIDictRefineStatus>(`/api/projects/${projectId}/ai-assist/dict/refine/stop`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({}),
  });
}

export async function stopAIScanEnrich(projectId: string) {
  return apiRequest<AIScanEnrichStatus>(`/api/projects/${projectId}/ai-assist/scan/enrich/stop`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({}),
  });
}

export async function fetchAIArtifacts(projectId: string, configFileName = 'config.yaml') {
  return apiRequest<AIArtifactListResponse>(
    `/api/projects/${projectId}/ai-assist/artifacts?config=${encodeURIComponent(configFileName)}`,
  );
}

export async function generateAIArtifact(
  projectId: string,
  payload: {
    config_file_name: string;
    artifact: AIArtifactType;
    allow_restricted: boolean;
  } & AIAssistProfilePayload,
) {
  return apiRequest<AIArtifactJobStatus>(
    `/api/projects/${projectId}/ai-assist/artifacts/generate`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
  );
}

export async function fetchAIArtifactJobStatus(projectId: string) {
  return apiRequest<AIArtifactJobStatus>(
    `/api/projects/${projectId}/ai-assist/artifacts/status`,
  );
}

export async function stopAIArtifactGeneration(projectId: string) {
  return apiRequest<AIArtifactJobStatus>(
    `/api/projects/${projectId}/ai-assist/artifacts/stop`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({}),
    },
  );
}

export async function publishAIArtifact(
  projectId: string,
  payload: {
    config_file_name: string;
    artifact: AIArtifactType;
    items: Array<{ id: string; value: Record<string, unknown> }>;
  },
) {
  return apiRequest<AIArtifactPublishResponse>(
    `/api/projects/${projectId}/ai-assist/artifacts/publish`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
  );
}

// ---- Route Map API functions ----

export async function fetchProjectRouteMap(projectId: string) {
  return apiRequest<ProjectRouteMapResponse>(`/api/projects/${projectId}/routemap`);
}

export async function saveProjectRouteMap(projectId: string, payload: ProjectRouteMapSavePayload) {
  return apiRequest<{ success: boolean }>(
    `/api/projects/${projectId}/routemap`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
  );
}

// ---- Name Table API functions ----

export async function fetchNameTable(projectId: string) {
  return apiRequest<NameTableResponse>(`/api/projects/${projectId}/name-table`);
}

export async function generateNameTable(projectId: string) {
  return apiRequest<NameTableGenerateResponse>(`/api/projects/${projectId}/name-table/generate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
  });
}

export async function saveNameTable(projectId: string, names: NameEntry[]) {
  return apiRequest<NameTableSaveResponse>(`/api/projects/${projectId}/name-table/save`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ names }),
  });
}

export function getAiTranslateUrl(projectId: string) {
  const baseUrl = getBackendBaseUrl();
  return `${baseUrl}/api/projects/${projectId}/name-table/ai-translate`;
}

export async function fetchNameDict(projectId: string) {
  return apiRequest<NameDictResponse>(`/api/projects/${projectId}/name-dict`);
}

export async function fetchProjectLogs(projectId: string, tail = 2000) {
  return apiRequest<ProjectLogsResponse>(
    `/api/projects/${projectId}/logs?tail=${tail}`,
  );
}

export async function fetchPlugins() {
  const response = await apiRequest<PluginsResponse>('/api/plugins');
  return response.plugins;
}

export async function fetchProblemTypes() {
  const response = await apiRequest<ProblemTypesResponse>('/api/problem-types');
  return response.problem_types;
}

export async function fetchTranslationGuidelines() {
  const response = await apiRequest<{ guidelines: string[] }>('/api/translation-guidelines');
  return response.guidelines;
}

export async function fetchAppSettings() {
  return apiRequest<AppSettings>('/api/app-settings');
}

export async function fetchDefaultProjectConfigTemplate() {
  const response = await apiRequest<ProjectConfigTemplateResponse>('/api/project-config-template');
  return response.content;
}

export async function fetchPromptTemplates() {
  return apiRequest<PromptTemplatesResponse>('/api/prompt-templates');
}

// ---- Prompt Template localStorage helpers ----

const PROMPT_TEMPLATES_OVERRIDES_KEY = 'galtransl_prompt_templates_overrides';

export function loadPromptTemplateOverrides(): Record<string, PromptTemplateOverride> {
  try {
    const raw = localStorage.getItem(PROMPT_TEMPLATES_OVERRIDES_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    if (typeof parsed === 'object' && parsed !== null) {
      return parsed as Record<string, PromptTemplateOverride>;
    }
    return {};
  } catch {
    return {};
  }
}

export function savePromptTemplateOverrides(overrides: Record<string, PromptTemplateOverride>): void {
  try {
    localStorage.setItem(PROMPT_TEMPLATES_OVERRIDES_KEY, JSON.stringify(overrides));
  } catch {
    // ignore storage errors
  }
}

export function getPromptTemplateOverride(name: string): PromptTemplateOverride | null {
  const overrides = loadPromptTemplateOverrides();
  const override = overrides[name];
  if (override && typeof override === 'object') {
    return override;
  }
  return null;
}

export function setPromptTemplateOverride(name: string, override: PromptTemplateOverride): void {
  const overrides = loadPromptTemplateOverrides();
  overrides[name] = override;
  savePromptTemplateOverrides(overrides);
}

export function deletePromptTemplateOverride(name: string): void {
  const overrides = loadPromptTemplateOverrides();
  delete overrides[name];
  savePromptTemplateOverrides(overrides);
}

export function getPromptTemplateOverridesForJob(translator: string): Record<string, PromptTemplateOverride> {
  const overrides = loadPromptTemplateOverrides();
  const override = overrides[translator];
  if (!override) return {};
  return { [translator]: override };
}

export async function updateAppSettings(settings: AppSettings) {
  return apiRequest<AppSettings>('/api/app-settings', {
    method: 'PUT',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(settings),
  });
}

// ---- Backend Profiles API types ----

export type BackendProfilesResponse = {
  profiles: Record<string, Record<string, unknown>>;
};

export type BackendProfileResponse = {
  name: string;
  profile: Record<string, unknown>;
};

type BackendProfilesMap = Record<string, Record<string, unknown>>;

// ---- Backend Profiles API functions ----

export async function fetchBackendProfiles() {
  return {
    profiles: readBackendProfilesStorage(),
  } satisfies BackendProfilesResponse;
}

export async function fetchBackendProfile(name: string) {
  const profile = getBackendProfile(name);
  if (!profile) {
    throw new Error(`profile not found: ${name}`);
  }
  return { name, profile } satisfies BackendProfileResponse;
}

/** 把 profile 變更同步到後端全域檔（最佳努力）：讓伺服器端也能以名稱解析 profile。 */
async function syncBackendProfileToServer(name: string, profile: Record<string, unknown> | null) {
  try {
    if (profile) {
      await apiRequest(`/api/backend-profiles/${encodeURIComponent(name)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ profile }),
      });
    } else {
      await apiRequest(`/api/backend-profiles/${encodeURIComponent(name)}`, { method: 'DELETE' });
    }
  } catch {
    // 伺服器未啟動或同步失敗時忽略；localStorage 仍是前端的資料來源
  }
}

export async function createBackendProfile(name: string, profile: Record<string, unknown>) {
  const trimmedName = name.trim();
  if (!trimmedName) {
    throw new Error('profile name is required');
  }
  const profiles = readBackendProfilesStorage();
  profiles[trimmedName] = cloneBackendProfile(profile);
  writeBackendProfilesStorage(profiles);
  await syncBackendProfileToServer(trimmedName, profiles[trimmedName]);
  return { success: true, name: trimmedName };
}

export async function updateBackendProfile(name: string, profile: Record<string, unknown>) {
  return createBackendProfile(name, profile);
}

export async function deleteBackendProfile(name: string) {
  const trimmedName = name.trim();
  if (!trimmedName) {
    throw new Error('profile name is required');
  }
  const profiles = readBackendProfilesStorage();
  if (!(trimmedName in profiles)) {
    throw new Error(`profile not found: ${trimmedName}`);
  }
  delete profiles[trimmedName];
  writeBackendProfilesStorage(profiles);
  if (getDefaultBackendProfile() === trimmedName) {
    setDefaultBackendProfile('');
  }
  await syncBackendProfileToServer(trimmedName, null);
  return { success: true, name: trimmedName };
}

// ---- Backend Profile connection test ----

export type BackendProfileTestResult = {
  backend: string;
  ok: boolean;
  available: boolean;
  provider?: string;
  model?: string;
  models?: string[];
  supportedReasoningEfforts?: string[];
  error?: string;
};

/** 逐區段測試 profile 連線（AppServer / OpenAI-Compatible / SakuraLLM）。 */
export async function testBackendProfile(profile: Record<string, unknown>) {
  return apiRequest<{ results: BackendProfileTestResult[] }>('/api/backend-profiles/test', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ profile }),
  });
}

// ---- OpenAI-Compatible model list query ----

export interface FetchOpenAIModelsPayload {
  endpoint: string;
  token: string;
  proxy?: { http?: string; https?: string } | string | null;
  timeout?: number;
}

export interface FetchOpenAIModelsResponse {
  models: string[];
  url: string;
}

export async function fetchOpenAIModels(payload: FetchOpenAIModelsPayload) {
  return apiRequest<FetchOpenAIModelsResponse>('/api/openai-models', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

// ---- Backend Profile Selection (localStorage) ----

const BACKEND_PROFILE_KEY = 'galtransl-backend-profile';
const BACKEND_PROFILES_STORAGE_KEY = 'galtransl-backend-profiles';
const DEFAULT_BACKEND_PROFILE_KEY = 'galtransl-default-backend-profile';
const TRANSLATOR_TEMPLATE_KEY = 'galtransl-project-translator-template';
const HOME_HISTORY_LIMIT_KEY = 'galtransl-home-history-limit';
const HOME_JOB_LIMIT_KEY = 'galtransl-home-job-limit';
const THEME_MODE_KEY = 'galtransl-theme-mode';
const CUSTOM_BACKGROUND_KEY = 'galtransl-custom-background';
const HIDE_BACKEND_CONSOLE_KEY = 'galtransl-hide-backend-console';
const CACHE_BROWSER_FONT_SIZE_KEY = 'galtransl-cache-browser-font-size';

export const HOME_HISTORY_LIMIT_DEFAULT = 20;
export const HOME_JOB_LIMIT_DEFAULT = 20;
export const HOME_LIST_LIMIT_MIN = 1;
export const HOME_LIST_LIMIT_MAX = 200;
export const CUSTOM_BACKGROUND_OPACITY_MIN = 0;
export const CUSTOM_BACKGROUND_OPACITY_MAX = 80;
export const CUSTOM_BACKGROUND_OPACITY_DEFAULT = 35;
export const CUSTOM_BACKGROUND_SURFACE_OPACITY_MIN = 18;
export const CUSTOM_BACKGROUND_SURFACE_OPACITY_MAX = 92;
export const CUSTOM_BACKGROUND_SURFACE_OPACITY_DEFAULT = 33;
export const HIDE_BACKEND_CONSOLE_DEFAULT = true;
export const CACHE_BROWSER_FONT_SIZE_MIN = 11;
export const CACHE_BROWSER_FONT_SIZE_MAX = 20;
export const CACHE_BROWSER_FONT_SIZE_DEFAULT = 14;

/** Custom event dispatched when the global default backend profile changes. */
export const BACKEND_PROFILES_CHANGE_EVENT = 'galtransl:backend-profiles-change';
export const DEFAULT_BACKEND_PROFILE_CHANGE_EVENT = 'galtransl:default-backend-profile-change';
export const HOME_HISTORY_LIMIT_CHANGE_EVENT = 'galtransl:home-history-limit-change';
export const HOME_JOB_LIMIT_CHANGE_EVENT = 'galtransl:home-job-limit-change';
export const THEME_MODE_CHANGE_EVENT = 'galtransl:theme-mode-change';
export const CUSTOM_BACKGROUND_CHANGE_EVENT = 'galtransl:custom-background-change';
export const HIDE_BACKEND_CONSOLE_CHANGE_EVENT = 'galtransl:hide-backend-console-change';
export const CACHE_BROWSER_FONT_SIZE_CHANGE_EVENT = 'galtransl:cache-browser-font-size-change';

function cloneBackendProfile(profile: Record<string, unknown>): Record<string, unknown> {
  return JSON.parse(JSON.stringify(profile ?? {})) as Record<string, unknown>;
}

function readBackendProfilesStorage(): BackendProfilesMap {
  try {
    const raw = localStorage.getItem(BACKEND_PROFILES_STORAGE_KEY);
    if (!raw) {
      return {};
    }
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return {};
    }
    const profiles: BackendProfilesMap = {};
    for (const [name, value] of Object.entries(parsed as Record<string, unknown>)) {
      if (!name.trim()) {
        continue;
      }
      if (value && typeof value === 'object' && !Array.isArray(value)) {
        profiles[name] = cloneBackendProfile(value as Record<string, unknown>);
      }
    }
    return profiles;
  } catch {
    return {};
  }
}

function writeBackendProfilesStorage(profiles: BackendProfilesMap) {
  try {
    localStorage.setItem(BACKEND_PROFILES_STORAGE_KEY, JSON.stringify(profiles));
    window.dispatchEvent(new CustomEvent(BACKEND_PROFILES_CHANGE_EVENT, { detail: Object.keys(profiles) }));
  } catch {
    // ignore storage errors
  }
}

export function getBackendProfile(name: string): Record<string, unknown> | null {
  const trimmedName = name.trim();
  if (!trimmedName) {
    return null;
  }
  const profiles = readBackendProfilesStorage();
  return profiles[trimmedName] ? cloneBackendProfile(profiles[trimmedName]) : null;
}

export function getBackendProfileNames(): string[] {
  return Object.keys(readBackendProfilesStorage());
}

/** 翻譯可用的 profile：至少要有 OpenAI-Compatible 或 SakuraLLM 區段（AppServer 僅 AI Assist 可用）。 */
export function isTranslationBackendProfile(profile: Record<string, unknown> | null | undefined): boolean {
  return Boolean(profile && ('OpenAI-Compatible' in profile || 'SakuraLLM' in profile));
}

/** 翻譯後端下拉選單用的名單：排除只有 AppServer（Codex）的 AI Assist 專用 profile。 */
export function getTranslationBackendProfileNames(): string[] {
  const profiles = readBackendProfilesStorage();
  return Object.keys(profiles).filter((name) => isTranslationBackendProfile(profiles[name]));
}

export function resolveSelectedBackendProfile(projectDir: string): { name: string; profile: Record<string, unknown> | null } {
  const name = getSelectedBackendProfile(projectDir);
  if (!name) {
    return { name: '', profile: null };
  }
  return {
    name,
    profile: getBackendProfile(name),
  };
}

export function getSelectedBackendProfileJobPayload(projectDir: string): Pick<SubmitJobPayload, 'backend_profile' | 'backend_profile_data'> {
  const { name, profile } = resolveSelectedBackendProfile(projectDir);
  if (!profile) {
    return {};
  }
  return {
    ...(name ? { backend_profile: name } : {}),
    ...(profile ? { backend_profile_data: profile } : {}),
  };
}

/** Get the global default backend profile name. */
export function getDefaultBackendProfile(): string {
  try {
    return localStorage.getItem(DEFAULT_BACKEND_PROFILE_KEY) || '';
  } catch {
    return '';
  }
}

/** Set the global default backend profile name. Pass empty to clear. */
export function setDefaultBackendProfile(name: string) {
  try {
    if (name) {
      localStorage.setItem(DEFAULT_BACKEND_PROFILE_KEY, name);
    } else {
      localStorage.removeItem(DEFAULT_BACKEND_PROFILE_KEY);
    }
    window.dispatchEvent(new CustomEvent(DEFAULT_BACKEND_PROFILE_CHANGE_EVENT, { detail: name }));
  } catch {
    // ignore storage errors
  }
}

/**
 * Get the backend profile selected for a specific project.
 * Falls back to the global default if no project-specific selection exists.
 */
export function getSelectedBackendProfile(projectDir: string): string {
  try {
    const map = JSON.parse(localStorage.getItem(BACKEND_PROFILE_KEY) || '{}');
    if (map[projectDir] !== undefined) {
      return map[projectDir]; // may be empty string (explicitly chose "不使用")
    }
    // No project-specific selection → fall back to global default
    return getDefaultBackendProfile();
  } catch {
    return getDefaultBackendProfile();
  }
}

/**
 * Get the backend profile display value for a project's dropdown.
 * Returns '__default__' when no project-specific selection exists (following global default),
 * empty string for "don't use any", or a specific profile name.
 */
export function getSelectedBackendProfileDisplay(projectDir: string): string {
  try {
    const map = JSON.parse(localStorage.getItem(BACKEND_PROFILE_KEY) || '{}');
    if (map[projectDir] !== undefined) {
      return map[projectDir]; // '' or a specific name
    }
    // No project-specific selection → show as "following default"
    return '__default__';
  } catch {
    return '__default__';
  }
}

export function setSelectedBackendProfile(projectDir: string, profileName: string) {
  try {
    const map = JSON.parse(localStorage.getItem(BACKEND_PROFILE_KEY) || '{}');
    if (profileName === '__default__') {
      // "Follow global default" → remove the project-specific key entirely
      delete map[projectDir];
    } else {
      // Store even empty string — it means "explicitly don't use any global config".
      map[projectDir] = profileName;
    }
    localStorage.setItem(BACKEND_PROFILE_KEY, JSON.stringify(map));
  } catch {
    // ignore storage errors
  }
}

/**
 * Check whether a project has an explicit backend profile selection
 * (as opposed to falling back to the global default).
 */
export function hasExplicitBackendProfile(projectDir: string): boolean {
  try {
    const map = JSON.parse(localStorage.getItem(BACKEND_PROFILE_KEY) || '{}');
    return projectDir in map;
  } catch {
    return false;
  }
}

// ---- Translator Template Selection (localStorage) ----

/**
 * Get the translator template selected for a specific project.
 */
export function getSelectedTranslatorTemplate(projectDir: string): string {
  try {
    const map = JSON.parse(localStorage.getItem(TRANSLATOR_TEMPLATE_KEY) || '{}');
    return typeof map[projectDir] === 'string' ? map[projectDir] : '';
  } catch {
    return '';
  }
}

/**
 * Persist translator template selection for a specific project.
 */
export function setSelectedTranslatorTemplate(projectDir: string, translatorName: string) {
  try {
    const map = JSON.parse(localStorage.getItem(TRANSLATOR_TEMPLATE_KEY) || '{}');
    map[projectDir] = translatorName;
    localStorage.setItem(TRANSLATOR_TEMPLATE_KEY, JSON.stringify(map));
  } catch {
    // ignore storage errors
  }
}

function normalizeHomeListLimit(value: unknown, fallback: number): number {
  const numeric = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(numeric)) {
    return fallback;
  }

  const integer = Math.trunc(numeric);
  if (integer < HOME_LIST_LIMIT_MIN) {
    return HOME_LIST_LIMIT_MIN;
  }
  if (integer > HOME_LIST_LIMIT_MAX) {
    return HOME_LIST_LIMIT_MAX;
  }
  return integer;
}

function normalizeCustomBackgroundSurfaceOpacity(value: unknown): number {
  const numeric = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(numeric)) {
    return CUSTOM_BACKGROUND_SURFACE_OPACITY_DEFAULT;
  }
  const integer = Math.trunc(numeric);
  if (integer < CUSTOM_BACKGROUND_SURFACE_OPACITY_MIN) {
    return CUSTOM_BACKGROUND_SURFACE_OPACITY_MIN;
  }
  if (integer > CUSTOM_BACKGROUND_SURFACE_OPACITY_MAX) {
    return CUSTOM_BACKGROUND_SURFACE_OPACITY_MAX;
  }
  return integer;
}

export function getHomeHistoryRetentionLimit(): number {
  try {
    const raw = localStorage.getItem(HOME_HISTORY_LIMIT_KEY);
    return normalizeHomeListLimit(raw, HOME_HISTORY_LIMIT_DEFAULT);
  } catch {
    return HOME_HISTORY_LIMIT_DEFAULT;
  }
}

export function setHomeHistoryRetentionLimit(limit: number): number {
  const normalized = normalizeHomeListLimit(limit, HOME_HISTORY_LIMIT_DEFAULT);
  try {
    localStorage.setItem(HOME_HISTORY_LIMIT_KEY, String(normalized));
    window.dispatchEvent(new CustomEvent(HOME_HISTORY_LIMIT_CHANGE_EVENT, { detail: normalized }));
  } catch {
    // ignore storage errors
  }
  return normalized;
}

export function getCacheBrowserFontSizePreference(): number {
  try {
    const raw = localStorage.getItem(CACHE_BROWSER_FONT_SIZE_KEY);
    return normalizeCacheBrowserFontSize(raw);
  } catch {
    return CACHE_BROWSER_FONT_SIZE_DEFAULT;
  }
}

export function setCacheBrowserFontSizePreference(size: number): number {
  const normalized = normalizeCacheBrowserFontSize(size);
  try {
    localStorage.setItem(CACHE_BROWSER_FONT_SIZE_KEY, String(normalized));
    window.dispatchEvent(new CustomEvent(CACHE_BROWSER_FONT_SIZE_CHANGE_EVENT, { detail: normalized }));
  } catch {
    // ignore storage errors
  }
  return normalized;
}

export function getHideBackendConsolePreference(): boolean {
  try {
    const raw = localStorage.getItem(HIDE_BACKEND_CONSOLE_KEY);
    return normalizeHideBackendConsole(raw);
  } catch {
    return HIDE_BACKEND_CONSOLE_DEFAULT;
  }
}

export function setHideBackendConsolePreference(enabled: boolean): boolean {
  const normalized = normalizeHideBackendConsole(enabled);
  try {
    localStorage.setItem(HIDE_BACKEND_CONSOLE_KEY, String(normalized));
    window.dispatchEvent(new CustomEvent(HIDE_BACKEND_CONSOLE_CHANGE_EVENT, { detail: normalized }));
  } catch {
    // ignore storage errors
  }
  return normalized;
}

export function getHomeJobRetentionLimit(): number {
  try {
    const raw = localStorage.getItem(HOME_JOB_LIMIT_KEY);
    return normalizeHomeListLimit(raw, HOME_JOB_LIMIT_DEFAULT);
  } catch {
    return HOME_JOB_LIMIT_DEFAULT;
  }
}

export function setHomeJobRetentionLimit(limit: number): number {
  const normalized = normalizeHomeListLimit(limit, HOME_JOB_LIMIT_DEFAULT);
  try {
    localStorage.setItem(HOME_JOB_LIMIT_KEY, String(normalized));
    window.dispatchEvent(new CustomEvent(HOME_JOB_LIMIT_CHANGE_EVENT, { detail: normalized }));
  } catch {
    // ignore storage errors
  }
  return normalized;
}

function normalizeThemeMode(value: unknown): ThemeMode {
  if (value === 'light' || value === 'dark' || value === 'system') {
    return value;
  }
  return 'system';
}

function normalizeCacheBrowserFontSize(value: unknown): number {
  const numeric = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(numeric)) {
    return CACHE_BROWSER_FONT_SIZE_DEFAULT;
  }
  const integer = Math.trunc(numeric);
  if (integer < CACHE_BROWSER_FONT_SIZE_MIN) {
    return CACHE_BROWSER_FONT_SIZE_MIN;
  }
  if (integer > CACHE_BROWSER_FONT_SIZE_MAX) {
    return CACHE_BROWSER_FONT_SIZE_MAX;
  }
  return integer;
}

function normalizeHideBackendConsole(value: unknown): boolean {
  if (typeof value === 'boolean') {
    return value;
  }
  if (value === 'true') {
    return true;
  }
  if (value === 'false') {
    return false;
  }
  return HIDE_BACKEND_CONSOLE_DEFAULT;
}

export function getThemeModePreference(): ThemeMode {
  try {
    const raw = localStorage.getItem(THEME_MODE_KEY);
    return normalizeThemeMode(raw);
  } catch {
    return 'system';
  }
}

export function setThemeModePreference(mode: ThemeMode): ThemeMode {
  const normalized = normalizeThemeMode(mode);
  try {
    localStorage.setItem(THEME_MODE_KEY, normalized);
    window.dispatchEvent(new CustomEvent(THEME_MODE_CHANGE_EVENT, { detail: normalized }));
  } catch {
    // ignore storage errors
  }
  return normalized;
}

function normalizeCustomBackgroundOpacity(value: unknown): number {
  const numeric = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(numeric)) {
    return CUSTOM_BACKGROUND_OPACITY_DEFAULT;
  }
  const integer = Math.trunc(numeric);
  if (integer < CUSTOM_BACKGROUND_OPACITY_MIN) {
    return CUSTOM_BACKGROUND_OPACITY_MIN;
  }
  if (integer > CUSTOM_BACKGROUND_OPACITY_MAX) {
    return CUSTOM_BACKGROUND_OPACITY_MAX;
  }
  return integer;
}

function defaultCustomBackgroundPreference(): CustomBackgroundPreference {
  return {
    imageDataUrl: '',
    imageName: '',
    opacity: CUSTOM_BACKGROUND_OPACITY_DEFAULT,
    surfaceOpacity: CUSTOM_BACKGROUND_SURFACE_OPACITY_DEFAULT,
  };
}

function normalizeCustomBackgroundPreference(value: unknown): CustomBackgroundPreference {
  if (!value || typeof value !== 'object') {
    return defaultCustomBackgroundPreference();
  }

  const preference = value as Partial<CustomBackgroundPreference>;
  const imageDataUrl = typeof preference.imageDataUrl === 'string' ? preference.imageDataUrl : '';
  const imageName = typeof preference.imageName === 'string' ? preference.imageName : '';
  return {
    imageDataUrl,
    imageName,
    opacity: normalizeCustomBackgroundOpacity(preference.opacity),
    surfaceOpacity: normalizeCustomBackgroundSurfaceOpacity(preference.surfaceOpacity),
  };
}

export function getCustomBackgroundPreference(): CustomBackgroundPreference {
  try {
    const raw = localStorage.getItem(CUSTOM_BACKGROUND_KEY);
    if (!raw) {
      return defaultCustomBackgroundPreference();
    }
    const parsed = JSON.parse(raw) as unknown;
    return normalizeCustomBackgroundPreference(parsed);
  } catch {
    return defaultCustomBackgroundPreference();
  }
}

/**
 * Persist the custom-background preference.
 *
 * Throws if `localStorage.setItem` fails (e.g. quota exceeded). Callers are
 * responsible for surfacing the error to the user — silently swallowing it
 * previously caused the "restart reverts to an older wallpaper" bug, because
 * the in-memory state diverged from what was actually persisted.
 */
export function setCustomBackgroundPreference(preference: CustomBackgroundPreference): CustomBackgroundPreference {
  const normalized = normalizeCustomBackgroundPreference(preference);
  localStorage.setItem(CUSTOM_BACKGROUND_KEY, JSON.stringify(normalized));
  window.dispatchEvent(new CustomEvent(CUSTOM_BACKGROUND_CHANGE_EVENT, { detail: normalized }));
  return normalized;
}

export function clearCustomBackgroundPreference(): CustomBackgroundPreference {
  const cleared = defaultCustomBackgroundPreference();
  try {
    localStorage.removeItem(CUSTOM_BACKGROUND_KEY);
    window.dispatchEvent(new CustomEvent(CUSTOM_BACKGROUND_CHANGE_EVENT, { detail: cleared }));
  } catch {
    // ignore storage errors
  }
  return cleared;
}

// ---- Internal ----

async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const baseUrl = getBackendBaseUrl();

  let response: Response;
  try {
    response = await fetch(`${baseUrl}${path}`, init);
  } catch {
    throw new ApiError(t('无法连接到后端：{0}', baseUrl), 0);
  }

  const data = (await response.json().catch(() => ({}))) as T & ErrorResponse;
  if (!response.ok) {
    throw new ApiError(data.error || t('请求失败：{0}', response.status), response.status);
  }

  return data;
}

function getBackendBaseUrl() {
  if (runtimeBackendBaseUrl) {
    return runtimeBackendBaseUrl;
  }
  const configured = import.meta.env.VITE_BACKEND_URL?.trim();
  return configured ? configured.replace(/\/$/, '') : DEFAULT_BACKEND_URL;
}

export function setRuntimeBackendBaseUrl(url: string | null) {
  runtimeBackendBaseUrl = url ? url.trim().replace(/\/$/, '') : null;
}

function shouldUseManagedDesktopBackend() {
  const baseUrl = getBackendBaseUrl();

  if (baseUrl === DEFAULT_BACKEND_URL) {
    return true;
  }

  try {
    const parsed = new URL(baseUrl);
    return parsed.port === '12333' && (parsed.hostname === '127.0.0.1' || parsed.hostname === 'localhost');
  } catch {
    return false;
  }
}
