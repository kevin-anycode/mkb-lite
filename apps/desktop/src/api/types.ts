export interface Versioned<T> {
  schema_version: 1;
  data: T;
}

export interface KnowledgeBase {
  id: string;
  name: string;
  color: string;
  created_at: string;
  document_count: number;
}

export interface DocumentSummary {
  id: string;
  knowledge_base_id: string;
  filename: string;
  path: string;
  media_type: string;
  size_bytes: number;
  modified_ns: number;
  status: string;
  error_code?: string | null;
  error_message?: string | null;
  updated_at: string;
}

export interface DocumentPage {
  items: DocumentSummary[];
  total: number;
  page: number;
  page_size: number;
}

export type JobStatus =
  | "PENDING"
  | "RUNNING"
  | "COMPLETED"
  | "COMPLETED_WITH_ERRORS"
  | "CANCELLED";

export interface Job {
  id: string;
  knowledge_base_id: string;
  status: JobStatus;
  total_items: number;
  succeeded_items: number;
  failed_items: number;
}

export interface JobPage {
  items: Job[];
  total: number;
  page: number;
  page_size: number;
}

export interface Locator {
  kind: "page" | "paragraph" | "slide" | "cell" | "line";
  value: string;
}

export interface SearchHit {
  chunk_id: string;
  document_id: string;
  knowledge_base_id: string;
  filename: string;
  highlighted_snippet: string;
  locators: Locator[];
  score: number;
  match_kind: "exact" | "related" | "possible";
}

export interface SearchPage {
  items: SearchHit[];
  total: number;
  page: number;
  page_size: number;
  semantic_available: boolean;
}

export interface SearchRequest {
  query: string;
  knowledge_base_ids: string[];
  media_types?: string[];
  modified_after_ns?: number;
  document_ids?: string[];
  page?: number;
  page_size?: number;
}

export type AnswerStatus = "COMPLETED" | "REFUSED" | "MODEL_UNAVAILABLE" | "FAILED";

export interface Citation {
  chunk_id: string;
  document_id: string;
  locators: Locator[];
}

export interface AskResult {
  conversation_id: string;
  message_id?: string | null;
  answer: string;
  status: AnswerStatus;
  citations: Citation[];
  engine?: string | null;
  notice?: string | null;
}

export interface ConversationSummary {
  id: string;
  title: string;
  knowledge_base_ids: string[];
  created_at: string;
  updated_at: string;
}

export interface ConversationPage {
  items: ConversationSummary[];
  total: number;
  page: number;
  page_size: number;
}

export interface ConversationMessage {
  id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  status: AnswerStatus;
  citations: Citation[];
  engine?: string | null;
  created_at: string;
}

export interface SourceExcerpt {
  document_id: string;
  chunk_id: string;
  filename: string;
  media_type: string;
  text: string;
  locators: Locator[];
}

export interface Favorite {
  id: string;
  kind: "answer" | "source";
  target_id: string;
  title: string;
  content: string;
  snapshot: {
    conversation_id?: string;
    citations?: Citation[];
    document_id?: string;
    locators?: Locator[];
  };
  created_at: string;
}

export interface FavoritePage {
  items: Favorite[];
  total: number;
  page: number;
  page_size: number;
}

export interface WebClip {
  id: string;
  url: string;
  url_key: string;
  title: string;
  knowledge_base_id: string;
  file_name: string;
  file_path: string;
  created_at: string;
}

export interface WebClipPage {
  items: WebClip[];
  total: number;
  page: number;
  page_size: number;
}

export interface WebClipMutationResult {
  clip: WebClip;
  duplicate: boolean;
}

export interface DocumentContent {
  document_id: string;
  filename: string;
  media_type: string;
  size_bytes: number;
  chunks: Array<{ ordinal: number; text: string; locators: Locator[] }>;
}

export interface ScanRoot {
  label: string;
  path: string;
}

export interface ScanDrive {
  path: string;
  total_bytes: number;
  free_bytes: number;
}

export interface ScanRoots {
  items: ScanRoot[];
  drives: ScanDrive[];
}

export interface ScannedFile {
  path: string;
  size_bytes: number;
  modified_ns: number;
  already_imported: boolean;
}

export interface ScanResult {
  roots: string[];
  items: ScannedFile[];
  skipped_files?: number;
  skipped_folders?: number;
  skipped_reasons?: Record<string, number>;
}

export type DocumentScanState = "IDLE" | "SCANNING" | "COMPLETED" | "CANCELLED" | "FAILED";

/** 后台扫描任务状态：start 后立即返回，前端轮询直到 COMPLETED/FAILED/CANCELLED。 */
export interface DocumentScanStatus {
  run_id: string | null;
  state: DocumentScanState;
  roots: string[];
  /** 已遍历的文件数（含被过滤的），用于显示扫描进度。 */
  scanned_files: number;
  /** 已命中的可导入文档数。 */
  kept_files: number;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
  result: ScanResult | null;
}

export type TaskNotificationKind =
  | "import"
  | "document_scan"
  | "duplicate_scan"
  | "model_installation";

export type TaskNotificationLevel = "success" | "warning" | "error" | "info";

/** 后台任务终态通知（导入 / 扫描 / 模型安装），id 稳定可用于去重。 */
export interface TaskNotification {
  id: string;
  kind: TaskNotificationKind;
  level: TaskNotificationLevel;
  title: string;
  message: string;
  created_at: string;
  target: "tasks" | "libraries" | "duplicates" | "settings";
  ref_id: string;
}

export interface NotificationFeed {
  items: TaskNotification[];
  generated_at: string;
}

export interface ImportRoot {
  id: string;
  knowledge_base_id: string;
  path: string;
  recursive: boolean;
  watch_mode: string;
  last_error: string | null;
}

export interface CloudModelPreset {
  id: string;
  label: string;
  base_url: string;
  model: string;
  path?: string;
}

export interface CloudModelStatus {
  configured: boolean;
  provider: string;
  base_url: string;
  model: string;
  enabled: boolean;
  has_key: boolean;
  key_preview: string;
}

export interface CloudModelTestResult {
  ok: boolean;
  latency_ms: number;
  sample: string;
}

export interface StorageStatus {
  uploads_root: string;
  default_root: string;
  is_default: boolean;
  file_count: number;
  total_bytes: number;
}

export interface StorageChangeResult extends StorageStatus {
  moved: number;
  skipped_missing: number;
}

export interface ErrorPayload {
  code: string;
  message: string;
  retryable: boolean;
}

export type ExperienceProfile = "FAST" | "BALANCED" | "QUALITY";
export type ModelInstallationStatus =
  | "NOT_INSTALLED"
  | "PENDING"
  | "DOWNLOADING"
  | "PAUSED"
  | "VERIFYING"
  | "ACTIVATING"
  | "READY"
  | "FAILED"
  | "CANCELLED";

export interface ModelProfile {
  profile: ExperienceProfile;
  label: string;
  download_bytes: number;
  install_bytes: number;
  available: boolean;
  recommended: boolean;
}

export interface ModelCatalog {
  profiles: ModelProfile[];
  recommendation_reason: string;
  install_allowed: boolean;
  free_disk_bytes: number;
}

export interface InstalledModelInfo {
  id: string;
  name: string;
  role: string;
}

export interface ModelInstallation {
  status: ModelInstallationStatus;
  profile: ExperienceProfile | null;
  bytes_downloaded: number;
  bytes_total: number;
  component_label: string | null;
  error_code: string | null;
  error_message: string | null;
  ai_available: boolean;
  models: InstalledModelInfo[];
}

export interface LocalFileHit {
  path: string;
  name: string;
  parent_path: string;
  extension: string;
  size_bytes: number;
  modified_ns: number;
  importable: boolean;
  already_imported: boolean;
  match_kind: "name" | "pinyin" | "initials" | "path";
}

export interface LocalFileSearchResult {
  query: string;
  items: LocalFileHit[];
}

export interface FileIndexRoot {
  id: string;
  label: string;
  path: string;
  file_count: number;
  last_scan_at: string | null;
  last_error: string | null;
}

export interface FileIndexStatus {
  scanning: boolean;
  total_files: number;
  last_scan_at: string | null;
  roots: FileIndexRoot[];
}

export interface WorklogAttachment {
  name: string;
  path: string;
}

export type WorklogStatus = "planned" | "in_progress" | "done" | "cancelled";

export interface WorklogEntry {
  id: string;
  entry_date: string;
  title: string;
  hours: number;
  start_time: string | null;
  end_time: string | null;
  status: "planned" | "in_progress" | "done" | "cancelled";
  attachments: WorklogAttachment[];
  created_at: string;
  updated_at: string;
}

export interface WorklogEntryPage {
  date: string;
  items: WorklogEntry[];
}

export interface WorklogWeeklyReport {
  week_start: string;
  week_end: string;
  total_hours: number;
  done_count: number;
  planned_count: number;
  days: Array<{ date: string; hours: number; tasks: string[] }>;
  status_counts: Partial<Record<WorklogStatus, number>>;
  avg_hours: number;
  overview: string;
  highlights: string[];
  suggestions: string[];
  model_available: boolean;
}

export type CompareItemKind = "modified" | "added" | "removed" | "same";

export interface CompareDiffItem {
  kind: CompareItemKind;
  left_text: string | null;
  right_text: string | null;
  left_index: number | null;
  right_index: number | null;
  similarity: number | null;
}

export interface CompareResult {
  id: string;
  left_path: string;
  right_path: string;
  left_name: string;
  right_name: string;
  left_paragraphs: number;
  right_paragraphs: number;
  modified_count: number;
  added_count: number;
  removed_count: number;
  same_count: number;
  items: CompareDiffItem[];
  created_at: string;
}

export interface CompareHistoryItem {
  id: string;
  left_path: string;
  right_path: string;
  left_name: string;
  right_name: string;
  left_paragraphs: number;
  right_paragraphs: number;
  modified_count: number;
  added_count: number;
  removed_count: number;
  same_count: number;
  created_at: string;
}

export interface CompareHistoryPage {
  items: CompareHistoryItem[];
  total: number;
  page: number;
  page_size: number;
}

export type ExcelQueryKind = "filter" | "aggregate" | "unknown" | "unavailable";

export interface ExcelCellRow {
  row: number;
  cells: Record<string, unknown>;
}

export interface ExcelGroupRow {
  key: string;
  value: number | null;
  count: number;
}

export interface ExcelQueryResult {
  kind: ExcelQueryKind;
  question: string;
  file_name: string;
  sheet: string | null;
  understood: boolean;
  columns: string[];
  rows: ExcelCellRow[];
  groups: ExcelGroupRow[];
  matched_count: number;
  summary: string;
  engine: string | null;
  notice: string | null;
}

export interface ExcelQueryHistoryItem {
  id: string;
  file_name: string;
  question: string;
  kind: ExcelQueryKind;
  sheet: string | null;
  understood: boolean;
  summary: string;
  engine: string | null;
  created_at: string;
}

export interface ExcelQueryHistoryPage {
  items: ExcelQueryHistoryItem[];
  total: number;
  page: number;
  page_size: number;
}

export type DuplicateScanState =
  | "IDLE"
  | "SCANNING"
  | "PAUSED"
  | "COMPLETED"
  | "CANCELLED"
  | "FAILED";

export type DuplicateScanPhase = "name" | "exact" | "text" | "done";

export type DuplicateGroupKind = "NAME" | "EXACT" | "TEXT_SAME" | "SIMILAR";

export interface DuplicateScanStatus {
  run_id: string | null;
  state: DuplicateScanState;
  phase: DuplicateScanPhase;
  roots: string[];
  total_files: number;
  processed_files: number;
  skipped_files: number;
  group_count: number;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
}

export interface DuplicateGroupMember {
  path: string;
  name: string;
  parent_path: string;
  extension: string;
  size_bytes: number;
  modified_ns: number;
}

export interface DuplicateGroup {
  id: string;
  kind: DuplicateGroupKind;
  member_count: number;
  total_bytes: number;
  similarity: number | null;
  members: DuplicateGroupMember[];
}

export interface DuplicateScanGroupsPage {
  run_id: string | null;
  run_state: DuplicateScanState;
  items: DuplicateGroup[];
  total: number;
  page: number;
  page_size: number;
}

export interface SelectionSearchPoll {
  seq_id: number;
  status: "captured" | "error" | "none";
  text: string;
  error_code: string | null;
  message: string | null;
  captured_at: number | null;
  hotkey_registered: boolean;
  hotkey_conflict: boolean;
  hotkey_error: string | null;
}

export interface HotkeyConfig {
  enabled: boolean;
  launch_window: boolean;
  accelerator: string;
  registered: boolean;
  conflict: boolean;
  error: string | null;
  quick_enabled: boolean;
  quick_accelerator: string;
}

export interface ReminderItem {
  id: string;
  kind: "worklog" | "mail" | "custom";
  kind_label: string;
  title: string;
  detail: string;
  time: string;
  view: "worklog" | "mail" | "settings" | "home";
}

export interface ReminderList {
  items: ReminderItem[];
  count: number;
  /** 全部日期里未完成（非 done/cancelled）的工作日志数，侧栏角标用。 */
  pending_worklogs?: number;
}

export interface ReminderHistoryItem {
  id: string;
  /** 提醒设定的日期（ISO yyyy-mm-dd）。 */
  date: string;
  time: string;
  text: string;
  /** 是否到点弹过卡（false 多半是当天服务没运行，错过没弹）。 */
  fired: boolean;
}

export interface ReminderHistoryList {
  items: ReminderHistoryItem[];
  count: number;
}

export interface ShellIntegrationStatus {
  installed: boolean;
  keys_present: number;
  keys_total: number;
  script_path: string;
  script_found: boolean;
  exe_path: string;
  labels: string[];
  command_preview: string;
}

/** 右键动作：import 带 job_id（任务中心跟踪）；search 带 query（文件名去扩展名）。 */
export interface ShellAction {
  id: string;
  kind: "import" | "search";
  status: "pending" | "consumed";
  job_id: string | null;
  query: string | null;
  paths: string[];
}

export interface ResearchTopic {
  id: string;
  question: string;
  keywords: string[];
  feed_urls: string[];
  enabled: boolean;
  last_run_at: string | null;
  last_status: string;
  phase: string;
  phase_error: string;
  created_at: string;
}

export interface TextExtractSegment {
  start?: string;
  end?: string;
  text: string;
}

export interface TextExtractJob {
  id: string;
  kind: "image" | "audio" | "video";
  source_path: string;
  engine: string;
  status: "pending" | "running" | "done" | "failed" | "cancelled";
  progress: number;
  segments: TextExtractSegment[];
  error: string | null;
  created_at: string;
  updated_at: string;
}

export interface VaultStatus {
  configured: boolean;
  unlocked: boolean;
  auto_lock_minutes: number;
}

export interface VaultEntry {
  id: string;
  parent_id: string | null;
  kind: "folder" | "file";
  name: string;
  size_bytes: number;
  created_at: string;
  updated_at: string;
}

export interface VaultFolderRef {
  id: string;
  path: string;
}

export interface VaultSkippedFile {
  name: string;
  reason: string;
}

export interface VaultUploadResult {
  items: VaultEntry[];
  skipped: VaultSkippedFile[];
}

export interface ToolResult {
  id: string;
  tool: string;
  output_path: string | null;
  output_name: string | null;
  size_bytes: number;
  message: string;
  created_at: string;
}

export interface CorrectionChange {
  line: number;
  before: string;
  after: string;
  kinds: string[];
}

export interface CorrectionStats {
  lines: number;
  changed_lines: number;
  characters_before: number;
  characters_after: number;
  kinds: Record<string, number>;
}

export interface OcrCorrection {
  original_text: string;
  corrected_text: string;
  changes: CorrectionChange[];
  stats: CorrectionStats;
}

export interface ScanCorrectionResult {
  job: ToolResult;
  source_kind: "image" | "pdf";
  page_count: number;
  processed_pages: number;
  correction: OcrCorrection;
}

export type RenameStatus = "ready" | "unchanged" | "conflict" | "invalid";

export interface RenameRule {
  find: string;
  replace: string;
  prefix: string;
  suffix: string;
  numbering: boolean;
  number_start: number;
  number_step: number;
  number_digits: number;
  number_position: "prefix" | "suffix";
  number_separator: string;
  date_prefix: boolean;
  date_format: string;
  date_source: "modified" | "today";
  case: "keep" | "lower" | "upper";
  collapse_spaces: boolean;
}

export interface RenamePreviewItem {
  source_path: string;
  original_name: string;
  new_name: string;
  status: RenameStatus;
  reason: string;
}

export interface RenamePreview {
  items: RenamePreviewItem[];
  ready_count: number;
  unchanged_count: number;
  conflict_count: number;
  invalid_count: number;
  can_apply: boolean;
}

export interface RenameAppliedItem {
  source_path: string;
  original_name: string;
  new_name: string;
  status: "renamed" | "skipped" | "failed";
  reason: string;
}

export interface RenameApplyResult {
  rename_id: string;
  renamed_count: number;
  skipped_count: number;
  failed_count: number;
  items: RenameAppliedItem[];
  message: string;
}

export interface RenameUndoResult {
  rename_id: string;
  restored_count: number;
  skipped_count: number;
  items: RenameAppliedItem[];
  message: string;
}

export interface RenameOperationSummary {
  id: string;
  created_at: string;
  undone: boolean;
  file_count: number;
  folder: string;
  names: string[];
}

export type DanmakuTheme = "dark" | "ocean" | "light" | "pink";

