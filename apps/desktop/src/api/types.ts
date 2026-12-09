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

export type MailAccountKind = "imap" | "eml";

export interface MailAccount {
  id: string;
  kind: MailAccountKind;
  display_name: string;
  address: string | null;
  server_host: string | null;
  server_port: number | null;
  created_at: string;
  last_sync_at: string | null;
  last_sync_error: string | null;
}

export interface MailSyncSummary {
  account_id: string;
  created: number;
  updated: number;
  unchanged: number;
  failed: number;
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

export interface MailSyncSettings {
  auto_sync_enabled: boolean;
  interval_minutes: number;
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

export interface MailMessageItem {
  id: string;
  account_id: string;
  thread_key: string;
  subject: string;
  sender_address: string;
  sender_display: string;
  sent_at: string | null;
  paragraphs: string[];
  attachments?: string[];
  analysis_status: "PENDING" | "ANALYZED" | "NEEDS_MANUAL" | "SKIPPED";
}

export interface MailAnalysisResult {
  message_id: string;
  category: string;
  summary: string;
  action_required: boolean;
  action_title: string | null;
  action_owner: "me" | "other" | "unknown";
  due_at: string | null;
  due_text: string | null;
  priority: "high" | "normal" | "low";
  confidence: number;
  evidence_ids: string[];
  risks: string[];
  waiting_for: string[];
}

export interface MailMessageDetail {
  message: MailMessageItem;
  analysis: MailAnalysisResult | null;
}

export interface MailMessagePage {
  items: MailMessageItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface MailTodoItem {
  id: string;
  account_id: string;
  thread_key: string;
  message_id: string;
  title: string;
  owner: "me" | "other" | "unknown";
  due_at: string | null;
  priority: "high" | "normal" | "low";
  confidence: number;
  evidence_ids: string[];
  status: "SUGGESTED" | "CONFIRMED" | "DONE" | "IGNORED" | "RESOLVED";
  created_at: string;
  updated_at: string;
  completed_at: string | null;
  reminder_at: string | null;
}

export interface MailTodoBuckets {
  overdue: MailTodoItem[];
  today: MailTodoItem[];
  next7: MailTodoItem[];
  waiting: MailTodoItem[];
  needs_review: MailTodoItem[];
  done: MailTodoItem[];
}

export interface MailOverview {
  accounts: number;
  messages: number;
  pending_analysis: number;
  needs_review: number;
  overdue: number;
  today: number;
  next7: number;
  waiting: number;
}

export interface MailDigestStats {
  total: number;
  action_required: number;
  completed: number;
  overdue: number;
  waiting: number;
}

export interface MailDigestThread {
  thread_key: string;
  subject: string;
  participants: string[];
  message_count: number;
  latest_at: string | null;
  summary: string;
  evidence_ids: string[];
}

export interface MailWeeklyDigest {
  week_start: string;
  week_end: string;
  stats: MailDigestStats;
  total_delta: number;
  threads: MailDigestThread[];
  model_available: boolean;
  action_todo_ids: string[];
  action_message_ids: string[];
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

/** 宠物造型 id：与 mkb_core.runtime.pet_anim.PET_KINDS（16 只）保持一致。 */
export type PetKind =
  | "dolphin"
  | "capybara"
  | "puffer"
  | "seal"
  | "simba"
  | "marmot"
  | "penguin"
  | "raccoon"
  | "redpanda"
  | "alpaca"
  | "koala"
  | "leopard"
  | "mole"
  | "honeybadger"
  | "sloth";

export interface PetConfig {
  /** 当前设备是否支持桌面宠物（非 Windows 或宠物未启动时为 false）。 */
  available: boolean;
  enabled: boolean;
  /** 用户设置的大小倍率（0.6 ~ 1.6，1 为标准）。 */
  scale: number;
  /** 当前宠物造型：海豚默认免费，其余造型为 Pro 宠物。 */
  kind: PetKind;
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

export interface BriefingItem {
  tag: string;
  title: string;
  summary: string;
  url: string;
  source: string;
  published_at: string;
  relevance: number;
}

export interface BriefingPayload {
  items: BriefingItem[];
  fetched_count: number;
  selected_count: number;
  degraded: boolean;
  errors: string[];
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

export interface BriefingReport {
  id: string;
  topic_id: string;
  report_date: string;
  title: string;
  overview: string;
  payload: BriefingPayload;
  status: string;
  created_at: string;
}

export interface BriefingTodayItem {
  report_id: string;
  topic_id: string;
  question: string;
  title: string;
  headline: string;
  headline_url: string;
  item_count: number;
  overview: string;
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

export interface BriefingReportPage {
  items: BriefingReport[];
  total: number;
  page: number;
  page_size: number;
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

export interface MeetingAction {
  id: string;
  meeting_id: string;
  title: string;
  owner: string;
  due_text: string;
  done: boolean;
  created_at: string;
}

export interface Meeting {
  id: string;
  title: string;
  meeting_at: string | null;
  transcript: string;
  summary: string;
  decisions: string[];
  attendees: string[];
  risks: string[];
  model_available: boolean;
  actions: MeetingAction[];
  created_at: string;
  updated_at: string;
}

export interface MailReplyDraft {
  subject: string;
  body: string;
  tone: "concise" | "friendly" | "formal";
  model_available: boolean;
  note: string;
}

export type LicenseEdition = "free" | "trial" | "pro" | "team" | "enterprise";

export interface LicenseLimits {
  ask_per_day: number | null;
  tools_per_day: number | null;
  knowledge_bases: number | null;
}

export interface LicenseUsage {
  ask_today: number;
  tools_today: number;
  day: string;
}

export interface LicenseSeatUsage {
  /** 商店统计到的不同电脑数 */
  machines: number;
  seats: number;
  over: boolean;
  checked_at: string;
}

export interface LicenseStatus {
  edition: LicenseEdition;
  edition_label: string;
  paid: boolean;
  licensed_to: string;
  seats: number;
  machine_code: string;
  features: string[];
  limits: LicenseLimits;
  usage: LicenseUsage;
  trial_started_at: string | null;
  trial_days_left: number | null;
  expires_at: string | null;
  perpetual: boolean;
  note: string;
  /** 当前授权编号；自动上报激活台账用 */
  license_id?: string;
  /** 最近一次上报的席位占用；没上报过则为空 */
  seat_usage?: LicenseSeatUsage | null;
}

/** 商店领取会话：应用创建后用浏览器付款，回来后轮询即可。 */
export interface LicensePurchaseStart {
  claim_id: string;
  checkout_url: string;
  expires_at: string | null;
  plan: string;
  machine: string;
  opened: boolean;
}

export type LicensePurchaseState = "open" | "pending" | "paid" | "expired" | "unknown";

export interface LicensePurchasePoll {
  status: LicensePurchaseState;
  plan_name: string | null;
  license_status: LicenseStatus | null;
}

/** 局域网协作（M4 界面）：状态 / 设备 / 消息 / 传输 / 诊断。 */
export type LanFirewall = "unknown" | "missing" | "rule_present";

export interface LanStatus {
  licensed: boolean;
  edition: string;
  enabled: boolean;
  running: boolean;
  device_id: string;
  display_name: string;
  ip: string;
  port: number;
  group_id: string;
  group_label: string;
  online: number;
  unread: number;
  waiting_confirm: number;
  firewall: LanFirewall;
  muted_until: string | null;
  visible: boolean;
  last_error: string | null;
}

export interface LanPeer {
  device_id: string;
  display_name: string;
  hostname: string;
  ip: string;
  port: number;
  online: boolean;
  blocked: boolean;
  visible: boolean;
  last_seen_at: string | null;
  /** 对端心跳广播的头像版本。 */
  avatar_version?: number;
  /** 本机已缓存的头像版本。 */
  avatar_cached_version?: number;
}

export type LanMessageKind = "text" | "file" | "system";
export type LanMessageStatus = "sending" | "sent" | "failed" | "received";

export interface LanMessage {
  id: string;
  conversation_id: string;
  group_id: string;
  sender_id: string;
  sender_name: string;
  to_device_id?: string;
  direction: "in" | "out";
  seq: number | null;
  kind: LanMessageKind;
  body: string;
  attachment_id: string | null;
  status: LanMessageStatus;
  created_at: string;
  read_at: string | null;
}

export interface LanConversation {
  conversation_id: string;
  kind: "group" | "dm";
  peer_id: string | null;
  title: string;
  preview: string;
  last_at: string | null;
  unread: number;
}

export interface LanMessagePage {
  items: LanMessage[];
  total: number;
  unread: number;
}

/** 会话级群发文件的结果：record 是留在聊天流里的 kind=file 消息。 */
export interface LanConversationSendResult {
  mode: "conversation";
  results: Record<string, string>;
  record: LanMessage;
}

export interface LanTransferItem {
  kind: "file" | "dir";
  name: string;
  size: number;
  sha256: string | null;
  rel_path: string | null;
}

export type LanTransferStatus =
  | "accepted"
  | "transferring"
  | "done"
  | "failed"
  | "rejected"
  | "waiting_confirm";

export interface LanTransfer {
  id: string;
  peer_id: string;
  peer_name: string;
  direction: "in" | "out";
  status: LanTransferStatus;
  items: LanTransferItem[];
  total_bytes: number;
  done_bytes: number;
  save_dir: string | null;
  error_code: string | null;
  created_at: string;
  updated_at: string;
}

export interface LanSettings {
  enabled: boolean;
  display_name: string;
  visible: boolean;
  muted_until: string | null;
  auto_accept_high_risk: boolean;
  receive_dir: string;
  listen_port: number;
  /** 桌面全屏弹幕：收发的消息横穿屏幕顶部。 */
  danmaku_enabled: boolean;
  /** 弹幕字号倍率（0.7–2.0）。 */
  danmaku_font_scale: number;
  /** 弹幕配色：预设主题键或 #RRGGBB(AA) 自定义背景色。 */
  danmaku_theme?: string;
  /** 本机头像：base64 PNG（空串 = 未设置）。 */
  avatar: string;
  /** 头像版本，随心跳广播。 */
  avatar_version: number;
}

export type DanmakuTheme = "dark" | "ocean" | "light" | "pink";

export interface LanSettingsUpdate {
  enabled?: boolean;
  display_name?: string;
  visible?: boolean;
  muted_until?: string | null;
  clear_mute?: boolean;
  auto_accept_high_risk?: boolean;
  receive_dir?: string;
  listen_port?: number;
  danmaku_enabled?: boolean;
  danmaku_font_scale?: number;
  danmaku_theme?: string;
  avatar?: string;
}

export interface LanSettingsResult {
  settings: LanSettings;
  status: LanStatus;
}

export interface LanInterfaceInfo {
  name: string;
  address: string;
  is_up: boolean;
  is_virtual: boolean;
  participates: boolean;
}

export interface LanDiscoveryStats {
  sent: number;
  received: number;
  invalid: number;
  peers_seen: number;
  last_packet_at: string | null;
  last_error: string | null;
}

export interface LanDiagnostics {
  local_ip: string;
  group_id: string;
  group_label: string;
  port: number;
  fingerprint: string;
  device_id: string;
  interfaces: LanInterfaceInfo[];
  discovery: LanDiscoveryStats | null;
  server_error: string | null;
  firewall: LanFirewall;
  firewall_error?: string | null;
  firewall_commands?: string[];
}

export interface LanFirewallRepair {
  state: LanFirewall;
  needs_admin: boolean;
  commands: string[];
  error: string | null;
}

export interface LanNetworkCheckItem {
  key: string;
  label: string;
  ok: boolean;
  detail: string;
  /** 一键修复动作：firewall / identity / purchase / enable / network / null */
  fix: string | null;
}

export interface LanNetworkCheck {
  ok: boolean;
  checks: LanNetworkCheckItem[];
}
