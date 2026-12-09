import { compareFilesForCompare, storedToken, uploadVaultFilesToService } from "./fetch-transport";
import type {
  AskResult,
  CloudModelPreset,
  CloudModelStatus,
  CloudModelTestResult,
  CompareHistoryPage,
  CompareResult,
  ConversationMessage,
  ConversationPage,
  DocumentContent,
  DocumentPage,
  DocumentScanStatus,
  DuplicateGroupKind,
  DuplicateScanGroupsPage,
  DuplicateScanStatus,
  ErrorPayload,
  ExcelQueryHistoryPage,
  ExcelQueryResult,
  Favorite,
  FavoritePage,
  FileIndexStatus,
  HotkeyConfig,
  Job,
  JobPage,
  LocalFileHit,
  LocalFileSearchResult,
  RenameApplyResult,
  RenamePreview,
  RenameRule,
  RenameOperationSummary,
  RenameUndoResult,
  ScanCorrectionResult,
  ToolResult,
  ImportRoot,
  KnowledgeBase,
  NotificationFeed,
  ReminderItem,
  ReminderHistoryList,
  ReminderList,
  ScanResult,
  ScanRoots,
  ExperienceProfile,
  ModelCatalog,
  ModelInstallation,
  SearchPage,
  SearchRequest,
  SelectionSearchPoll,
  ShellAction,
  ShellIntegrationStatus,
  SourceExcerpt,
  StorageChangeResult,
  StorageStatus,
  Versioned,
  WebClip,
  WebClipMutationResult,
  WebClipPage,
  WorklogEntry,
  WorklogStatus,
  TextExtractJob,
  WorklogEntryPage,
  WorklogWeeklyReport,
  VaultEntry,
  VaultFolderRef,
  VaultStatus,
  VaultUploadResult,
} from "./types";

export interface DesktopTransport {
  request<T>(method: string, path: string, body?: unknown): Promise<T>;
}

export class ApiError extends Error {
  constructor(
    public readonly code: string,
    message: string,
    public readonly retryable: boolean,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function isErrorPayload(value: unknown): value is ErrorPayload {
  if (typeof value !== "object" || value === null) return false;
  const candidate = value as Record<string, unknown>;
  return (
    typeof candidate.code === "string" &&
    typeof candidate.message === "string" &&
    typeof candidate.retryable === "boolean"
  );
}

function userSafeError(error: unknown): ApiError {
  if (isErrorPayload(error)) {
    if (error.code === "UNAUTHORIZED") {
      return new ApiError(error.code, "本机服务授权已失效，请重启应用。", false);
    }
    return new ApiError(error.code, error.message, error.retryable);
  }
  return new ApiError("SERVICE_UNAVAILABLE", "本机服务暂时不可用，请稍后重试。", true);
}

export class MkbClient {
  constructor(private readonly transport: DesktopTransport) {}

  private async versioned<T>(method: string, path: string, body?: unknown): Promise<T> {
    try {
      const response = await this.transport.request<Versioned<T>>(method, path, body);
      return response.data;
    } catch (error) {
      throw userSafeError(error);
    }
  }

  /** 快速搜索小窗用：全部文件库 id（搜索范围 = 全库）。 */
  async listKnowledgeBaseIds(): Promise<string[]> {
    const bases = await this.listKnowledgeBases();
    return bases.map((item) => item.id);
  }

  async listKnowledgeBases(): Promise<KnowledgeBase[]> {
    return this.versioned("GET", "/v1/knowledge-bases");
  }

  async createKnowledgeBase(name: string, color: string): Promise<KnowledgeBase> {
    return this.versioned("POST", "/v1/knowledge-bases", { name, color });
  }

  async renameKnowledgeBase(id: string, name: string): Promise<KnowledgeBase> {
    return this.versioned("PATCH", `/v1/knowledge-bases/${encodeURIComponent(id)}`, { name });
  }

  async deleteKnowledgeBase(id: string): Promise<void> {
    try {
      await this.transport.request("DELETE", `/v1/knowledge-bases/${encodeURIComponent(id)}`);
    } catch (error) {
      throw userSafeError(error);
    }
  }

  /** 创建商店领取会话并打开浏览器付款页。 */
  /** 查询领取会话；服务端已付款时会顺带完成本机激活。 */
  async listDocuments(id: string, page = 1, pageSize = 10): Promise<DocumentPage> {
    const path = `/v1/knowledge-bases/${encodeURIComponent(id)}/documents?page=${page}&page_size=${pageSize}`;
    return this.versioned("GET", path);
  }

  async getDocumentContent(documentId: string): Promise<DocumentContent> {
    return this.versioned("GET", `/v1/documents/${encodeURIComponent(documentId)}`);
  }

  async deleteDocument(documentId: string): Promise<void> {
    try {
      await this.transport.request("DELETE", `/v1/documents/${encodeURIComponent(documentId)}`);
    } catch (error) {
      throw userSafeError(error);
    }
  }

  async listScanRoots(): Promise<ScanRoots> {
    return this.versioned("GET", "/v1/system/scan-roots");
  }

  async scanDocuments(roots: string[]): Promise<ScanResult> {
    return this.versioned("POST", "/v1/system/scan-documents", { roots });
  }

  /** 后台扫描：立即返回 202，之后用 getDocumentScan 轮询进度。 */
  async startDocumentScan(roots: string[]): Promise<DocumentScanStatus> {
    return this.versioned("POST", "/v1/system/document-scan/start", { roots });
  }

  async getDocumentScan(): Promise<DocumentScanStatus> {
    return this.versioned("GET", "/v1/system/document-scan");
  }

  async cancelDocumentScan(): Promise<DocumentScanStatus> {
    return this.versioned("POST", "/v1/system/document-scan/cancel", {});
  }

  /** 后台任务通知时间线：导入 / 扫描 / 模型安装的终态，前端轮询后统一提醒。 */
  async getTaskNotifications(limit = 20): Promise<NotificationFeed> {
    return this.versioned("GET", `/v1/system/notifications?limit=${limit}`);
  }

  async revealInExplorer(path: string): Promise<void> {
    try {
      await this.transport.request("POST", "/v1/system/reveal-path", { path });
    } catch (error) {
      throw userSafeError(error);
    }
  }

  async getCloudModelPresets(): Promise<CloudModelPreset[]> {
    const result = await this.versioned<{ items: CloudModelPreset[] }>("GET", "/v1/cloud-model/presets");
    return result.items;
  }

  async getCloudModel(): Promise<CloudModelStatus> {
    return this.versioned("GET", "/v1/cloud-model");
  }

  async updateCloudModel(input: {
    provider: string;
    baseUrl: string;
    model: string;
    path?: string;
    enabled: boolean;
    apiKey?: string;
  }): Promise<CloudModelStatus> {
    return this.versioned("PUT", "/v1/cloud-model", {
      provider: input.provider,
      base_url: input.baseUrl,
      model: input.model,
      path: input.path || null,
      enabled: input.enabled,
      api_key: input.apiKey || null,
    });
  }

  async clearCloudModel(): Promise<void> {
    try {
      await this.transport.request("DELETE", "/v1/cloud-model");
    } catch (error) {
      throw userSafeError(error);
    }
  }

  async testCloudModel(): Promise<CloudModelTestResult> {
    return this.versioned("POST", "/v1/cloud-model/test");
  }

  async listCloudModels(input?: { baseUrl?: string; apiKey?: string }): Promise<string[]> {
    const result = await this.versioned<{ items: string[] }>("POST", "/v1/cloud-model/models", {
      base_url: input?.baseUrl || null,
      api_key: input?.apiKey || null,
    });
    return result.items;
  }

  async getStorage(): Promise<StorageStatus> {
    return this.versioned<StorageStatus>("GET", "/v1/storage");
  }

  async changeStorage(path: string): Promise<StorageChangeResult> {
    return this.versioned<StorageChangeResult>("PUT", "/v1/storage", { path });
  }

  async enqueueImport(id: string, paths: string[], recursive = true): Promise<Job> {
    return this.versioned("POST", "/v1/imports", {
      knowledge_base_id: id,
      paths,
      recursive,
      managed_copy: false,
    });
  }

  async listImportRoots(knowledgeBaseId: string): Promise<ImportRoot[]> {
    return this.versioned("GET", `/v1/import-roots?knowledge_base_id=${encodeURIComponent(knowledgeBaseId)}`);
  }

  async removeImportRoot(rootId: string): Promise<void> {
    try {
      await this.transport.request("DELETE", `/v1/import-roots/${encodeURIComponent(rootId)}`);
    } catch (error) {
      throw userSafeError(error);
    }
  }

  async listJobs(page = 1, pageSize = 10): Promise<JobPage> {
    return this.versioned("GET", `/v1/jobs?page=${page}&page_size=${pageSize}`);
  }

  async cancelJob(id: string): Promise<Job> {
    return this.versioned("POST", `/v1/jobs/${encodeURIComponent(id)}/cancel`);
  }

  async search(request: SearchRequest): Promise<SearchPage> {
    return this.versioned("POST", "/v1/search", request);
  }

  /** 本机文件名搜索（Listary 式）：依赖设置好的索引目录，索引不可用时返回空。 */
  async searchLocalFiles(query: string, limit = 6): Promise<LocalFileSearchResult> {
    try {
      return await this.versioned(
        "GET",
        `/v1/file-search?q=${encodeURIComponent(query)}&limit=${limit}`,
      );
    } catch (error) {
      if (error instanceof ApiError && error.code === "FILE_INDEX_UNAVAILABLE") {
        return { query, items: [] };
      }
      throw error;
    }
  }

  async addFileIndexRoot(path: string): Promise<void> {
    try {
      await this.transport.request("POST", "/v1/file-index/roots", { path });
      await this.transport.request("POST", "/v1/file-index/rescan");
    } catch (error) {
      throw userSafeError(error);
    }
  }

  async openLocalFile(path: string): Promise<void> {
    try {
      await this.transport.request("POST", "/v1/file-index/open", { path });
    } catch (error) {
      throw userSafeError(error);
    }
  }

  async getFileIndexStatus(): Promise<FileIndexStatus> {
    return this.versioned("GET", "/v1/file-index");
  }

  async listRecentLocalFiles(limit = 10): Promise<LocalFileHit[]> {
    const result = await this.versioned(
      "GET",
      `/v1/file-index/recent?limit=${limit}`,
    ) as { items: LocalFileHit[] };
    return result.items;
  }

  async removeFileIndexRoot(rootId: string): Promise<void> {
    try {
      await this.transport.request("DELETE", `/v1/file-index/roots/${encodeURIComponent(rootId)}`);
    } catch (error) {
      throw userSafeError(error);
    }
  }

  async rescanFileIndex(): Promise<void> {
    await this.transport.request("POST", "/v1/file-index/rescan");
  }

  async mergePdfs(paths: string[], outputName?: string): Promise<ToolResult> {
    return this.versioned("POST", "/v1/tools/merge-pdf", {
      paths,
      output_name: outputName || null,
    });
  }

  async splitPdf(path: string, outputName?: string): Promise<ToolResult> {
    return this.versioned("POST", "/v1/tools/split-pdf", {
      path,
      output_name: outputName || null,
    });
  }

  async compressPdf(path: string, outputName?: string): Promise<ToolResult> {
    return this.versioned("POST", "/v1/tools/compress-pdf", {
      path,
      output_name: outputName || null,
    });
  }

  async pdfToWord(path: string, outputName?: string): Promise<ToolResult> {
    return this.versioned("POST", "/v1/tools/pdf-to-word", {
      path,
      output_name: outputName || null,
    });
  }

  async imageToText(path: string, outputName?: string): Promise<ToolResult> {
    return this.versioned("POST", "/v1/tools/image-to-text", {
      path,
      output_name: outputName || null,
    });
  }

  async pdfTableToExcel(path: string, outputName?: string): Promise<ToolResult> {
    return this.versioned("POST", "/v1/tools/pdf-table-to-excel", {
      path,
      output_name: outputName || null,
    });
  }

  async correctScan(
    path: string,
    outputName?: string,
    extraRules?: { wrong: string; right: string }[],
  ): Promise<ScanCorrectionResult> {
    return this.versioned("POST", "/v1/tools/scan-correct", {
      path,
      output_name: outputName || null,
      extra_rules: extraRules ?? [],
    });
  }

  async previewBatchRename(
    paths: string[],
    rule: RenameRule,
  ): Promise<RenamePreview> {
    return this.versioned("POST", "/v1/tools/batch-rename/preview", {
      paths,
      rule,
    });
  }

  async applyBatchRename(
    paths: string[],
    rule: RenameRule,
  ): Promise<RenameApplyResult> {
    return this.versioned("POST", "/v1/tools/batch-rename/apply", {
      paths,
      rule,
    });
  }

  async undoBatchRename(renameId: string): Promise<RenameUndoResult> {
    return this.versioned(
      "POST",
      `/v1/tools/batch-rename/undo/${encodeURIComponent(renameId)}`,
    );
  }

  async listBatchRenameOperations(limit = 10): Promise<RenameOperationSummary[]> {
    const result = await this.versioned(
      "GET",
      `/v1/tools/batch-rename/operations?limit=${limit}`,
    ) as { items: RenameOperationSummary[] };
    return result.items;
  }

  async listToolResults(limit = 12): Promise<ToolResult[]> {
    const result = await this.versioned(
      "GET",
      `/v1/tools/recent?limit=${limit}`,
    ) as { items: ToolResult[] };
    return result.items;
  }

  async ask(question: string, knowledgeBaseIds: string[], conversationId?: string): Promise<AskResult> {
    return this.versioned("POST", "/v1/ask", {
      question,
      knowledge_base_ids: knowledgeBaseIds,
      conversation_id: conversationId ?? null,
    });
  }

  async listConversations(page = 1, pageSize = 10): Promise<ConversationPage> {
    return this.versioned("GET", `/v1/conversations?page=${page}&page_size=${pageSize}`);
  }

  async getConversation(id: string): Promise<ConversationMessage[]> {
    return this.versioned("GET", `/v1/conversations/${encodeURIComponent(id)}`);
  }

  async deleteConversation(id: string): Promise<void> {
    try {
      await this.transport.request("DELETE", `/v1/conversations/${encodeURIComponent(id)}`);
    } catch (error) {
      throw userSafeError(error);
    }
  }

  async listFavorites(query = "", page = 1, pageSize = 10): Promise<FavoritePage> {
    return this.versioned(
      "GET", `/v1/favorites?q=${encodeURIComponent(query)}&page=${page}&page_size=${pageSize}`,
    );
  }

  async lookupFavorite(kind: "answer" | "source", targetId: string): Promise<Favorite | null> {
    return this.versioned(
      "GET", `/v1/favorites/lookup?kind=${kind}&target_id=${encodeURIComponent(targetId)}`,
    );
  }

  async addFavorite(input: {
    kind: "answer" | "source";
    target_id: string;
    document_id?: string;
  }): Promise<Favorite> {
    return this.versioned("POST", "/v1/favorites", input);
  }

  async removeFavorite(id: string): Promise<void> {
    try {
      await this.transport.request("DELETE", `/v1/favorites/${encodeURIComponent(id)}`);
    } catch (error) {
      throw userSafeError(error);
    }
  }

  /** 网页一键收藏：列表（title/url 模糊过滤）。 */
  async listWebClips(query = "", page = 1, pageSize = 20): Promise<WebClipPage> {
    return this.versioned(
      "GET", `/v1/web-clips?q=${encodeURIComponent(query)}&page=${page}&page_size=${pageSize}`,
    );
  }

  /** 收藏网页：带 html = bookmarklet 通道；只带 url = 服务端抓取辅助入口。 */
  async createWebClip(input: {
    url: string;
    title?: string;
    html?: string;
    selected_text?: string;
  }): Promise<WebClipMutationResult> {
    return this.versioned("POST", "/v1/web-clips", input);
  }

  /** 搜索结果回链：按文档托管路径找来源 URL；没有记录返回 null。 */
  async lookupWebClipByPath(path: string): Promise<WebClip | null> {
    return this.versioned(
      "GET", `/v1/web-clips/lookup?path=${encodeURIComponent(path)}`,
    );
  }

  async removeWebClip(id: string): Promise<void> {
    try {
      await this.transport.request("DELETE", `/v1/web-clips/${encodeURIComponent(id)}`);
    } catch (error) {
      throw userSafeError(error);
    }
  }

  async getSource(documentId: string, chunkId: string): Promise<SourceExcerpt> {
    return this.versioned("GET", `/v1/sources/${encodeURIComponent(documentId)}/${encodeURIComponent(chunkId)}`);
  }

  async getSourcePath(documentId: string): Promise<string> {
    const result = await this.versioned<{ path: string }>("GET", `/v1/sources/${encodeURIComponent(documentId)}/path`);
    return result.path;
  }

  async openSourceFile(documentId: string): Promise<void> {
    try {
      await this.transport.request("POST", `/v1/sources/${encodeURIComponent(documentId)}/open`);
    } catch (error) {
      throw userSafeError(error);
    }
  }

  async getModelCatalog(): Promise<ModelCatalog> {
    return this.versioned("GET", "/v1/model-catalog");
  }

  async getModelInstallation(): Promise<ModelInstallation> {
    return this.versioned("GET", "/v1/model-installation");
  }

  async startModelInstallation(profile: ExperienceProfile): Promise<ModelInstallation> {
    return this.versioned("POST", "/v1/model-installation/start", { profile });
  }

  async pauseModelInstallation(): Promise<ModelInstallation> {
    return this.versioned("POST", "/v1/model-installation/pause");
  }

  async resumeModelInstallation(): Promise<ModelInstallation> {
    return this.versioned("POST", "/v1/model-installation/resume");
  }

  async retryModelInstallation(): Promise<ModelInstallation> {
    return this.versioned("POST", "/v1/model-installation/retry");
  }
  async listWorklogs(date: string): Promise<WorklogEntryPage> {
    return this.versioned(
      "GET", `/v1/worklogs?date=${encodeURIComponent(date)}`,
    );
  }

  async listWorklogsMonth(month: string): Promise<{
    month: string;
    items: WorklogEntry[];
  }> {
    return this.versioned(
      "GET", `/v1/worklogs/month?month=${encodeURIComponent(month)}`,
    );
  }

  async createWorklog(entry: {
    entry_date: string;
    title: string;
    hours: number;
    start_time?: string | null;
    end_time?: string | null;
    status: WorklogStatus;
  }): Promise<WorklogEntry> {
    return this.versioned("POST", "/v1/worklogs", entry);
  }

  async updateWorklog(
    entryId: string,
    patch: {
      title?: string;
      hours?: number;
      start_time?: string | null;
      end_time?: string | null;
      entry_date?: string;
      status?: WorklogStatus;
    },
  ): Promise<WorklogEntry> {
    return this.versioned(
      "POST", `/v1/worklogs/${encodeURIComponent(entryId)}`, patch,
    );
  }

  async submitTextExtract(paths: string[]): Promise<{ items: TextExtractJob[] }> {
    return this.versioned("POST", "/v1/extract", { paths });
  }

  async listTextExtracts(): Promise<{ items: TextExtractJob[] }> {
    return this.versioned("GET", "/v1/extract");
  }

  async cancelTextExtract(jobId: string): Promise<TextExtractJob> {
    return this.versioned("POST", `/v1/extract/${encodeURIComponent(jobId)}/cancel`);
  }

  async deleteTextExtract(jobId: string): Promise<void> {
    try {
      await this.transport.request("DELETE", `/v1/extract/${encodeURIComponent(jobId)}`);
    } catch (error) {
      throw userSafeError(error);
    }
  }

  /** 导出下载 URL（带查询令牌，新标签页直接下载）。 */
  textExtractExportUrl(jobIds: string[], format: "docx" | "pdf"): string {
    const token = encodeURIComponent(storedToken() ?? "");
    const ids = encodeURIComponent(jobIds.join(","));
    return `${window.location.origin}/v1/extract/export?job_ids=${ids}&format=${format}&token=${token}`;
  }

  async deleteWorklog(entryId: string): Promise<void> {
    try {
      await this.transport.request(
        "DELETE", `/v1/worklogs/${encodeURIComponent(entryId)}`,
      );
    } catch (error) {
      throw userSafeError(error);
    }
  }

  async uploadWorklogAttachments(
    entryId: string,
    files: File[],
  ): Promise<{ attachments: Array<{ name: string; path: string }> }> {
    const form = new FormData();
    for (const file of files) {
      form.append("files", file, file.name);
    }
    return this.versioned(
      "POST", `/v1/worklogs/${encodeURIComponent(entryId)}/attachments`, form,
    );
  }

  async openWorklogAttachment(entryId: string, index: number): Promise<void> {
    try {
      await this.transport.request(
        "POST",
        `/v1/worklogs/${encodeURIComponent(entryId)}/attachments/${index}/open`,
      );
    } catch (error) {
      throw userSafeError(error);
    }
  }

  async getWorklogWeeklyReport(until?: string): Promise<WorklogWeeklyReport> {
    const query = until ? `?until=${encodeURIComponent(until)}` : "";
    return this.versioned("GET", `/v1/worklogs/weekly-report${query}`);
  }

  async exportWorklogReport(format: "html" | "pdf", until?: string): Promise<void> {
    const query = until ? `?until=${encodeURIComponent(until)}` : "";
    const url =
      `${window.location.origin}/v1/worklogs/weekly-report/export?format=${format}${query}` +
      `&token=${encodeURIComponent(storedToken() ?? "")}`;
    window.open(url, "_blank");
  }

  async pickLocalFolder(): Promise<string | null> {
    const result = await this.versioned<{ path: string | null }>(
      "POST",
      "/v1/system/pick-folder",
    );
    return result.path;
  }

  /** 打开独立应用窗口（例如 settings），复用托盘同款开窗脚本。 */
  async openAppWindow(view: string): Promise<void> {
    await this.versioned("POST", "/v1/window/open", { view });
  }

  /** 按本地路径只读对比两份文档（Tauri 主入口）。 */
  async compareByPaths(leftPath: string, rightPath: string): Promise<CompareResult> {
    return this.versioned("POST", "/v1/compare", {
      left_path: leftPath,
      right_path: rightPath,
    });
  }

  /** 浏览器联调入口：multipart 上传恰好两份文件对比。 */
  async compareByFiles(files: [File, File]): Promise<CompareResult> {
    try {
      return await compareFilesForCompare(files, storedToken() ?? "");
    } catch (error) {
      throw userSafeError(error);
    }
  }

  async listCompareHistory(page = 1, pageSize = 10): Promise<CompareHistoryPage> {
    return this.versioned(
      "GET", `/v1/compare/history?page=${page}&page_size=${pageSize}`,
    );
  }

  async getCompareResult(compareId: string): Promise<CompareResult> {
    return this.versioned(
      "GET", `/v1/compare/${encodeURIComponent(compareId)}`,
    );
  }

  /** Excel 自然语言查数：按路径只读提问，四态统一返回（见 ExcelQueryResult）。 */
  async excelQuery(path: string, question: string): Promise<ExcelQueryResult> {
    return this.versioned("POST", "/v1/excel-query", { path, question });
  }

  async listExcelQueryHistory(page = 1, pageSize = 20): Promise<ExcelQueryHistoryPage> {
    return this.versioned(
      "GET", `/v1/excel-query/history?page=${page}&page_size=${pageSize}`,
    );
  }

  /** 重复文档扫描：只读发现，绝不自动删除或移动任何文件。roots 为空 = 全部索引范围。 */
  async startDuplicateScan(roots: string[] = []): Promise<DuplicateScanStatus> {
    return this.versioned("POST", "/v1/duplicate-scan/start", { roots });
  }

  async getDuplicateScan(): Promise<DuplicateScanStatus> {
    return this.versioned("GET", "/v1/duplicate-scan");
  }

  async pauseDuplicateScan(): Promise<DuplicateScanStatus> {
    return this.versioned("POST", "/v1/duplicate-scan/pause");
  }

  async resumeDuplicateScan(): Promise<DuplicateScanStatus> {
    return this.versioned("POST", "/v1/duplicate-scan/resume");
  }

  async cancelDuplicateScan(): Promise<DuplicateScanStatus> {
    return this.versioned("POST", "/v1/duplicate-scan/cancel");
  }

  async listDuplicateGroups(
    kind?: DuplicateGroupKind,
    page = 1,
    pageSize = 20,
  ): Promise<DuplicateScanGroupsPage> {
    const query = new URLSearchParams({
      page: String(page),
      page_size: String(pageSize),
    });
    if (kind) query.set("kind", kind);
    return this.versioned("GET", `/v1/duplicate-scan/groups?${query.toString()}`);
  }

  /** 划词搜索：轮询最新取词记录（调用即窗口心跳，3s 一次）。 */
  async pollSelectionSearch(): Promise<SelectionSearchPoll> {
    return this.versioned("GET", "/v1/selection-search/poll");
  }

  /**
   * 导航信号：托盘/快捷键打开时把已开的主窗切到对应页（3s 一次，seq_id 去重）。
   * 主窗口已存在时 mkb-open-window.ps1 只聚焦旧窗口、丢弃 view，
   * 已开的窗口只能靠这个信号知道「有人想让我去哪」。
   */
  async pollWindowNavigation(): Promise<{ seq_id: number; view: string | null; at: number | null }> {
    return this.versioned("GET", "/v1/window/navigation");
  }

  /** 划词热键当前配置与注册状态。 */
  async getHotkey(): Promise<HotkeyConfig> {
    return this.versioned("GET", "/v1/selection-search/hotkey");
  }

  /** 改键热更新：非法组合 400 HOTKEY_INVALID；冲突返回 200+conflict:true。 */
  async updateHotkey(input: {
    enabled: boolean;
    launch_window: boolean;
    accelerator: string;
    quick_enabled: boolean;
    quick_accelerator: string;
  }): Promise<HotkeyConfig> {
    return this.versioned("PUT", "/v1/selection-search/hotkey", input);
  }

  /** 待办提醒：今天的工作日志 + 自定义定时提醒。 */
  async getReminders(): Promise<ReminderList> {
    return this.versioned("GET", "/v1/reminders");
  }

  async getReminderHistory(query?: string, limit?: number): Promise<ReminderHistoryList> {
    const search = new URLSearchParams();
    if (query) search.set("query", query);
    if (limit) search.set("limit", String(limit));
    const suffix = search.toString() ? `?${search.toString()}` : "";
    return this.versioned("GET", `/v1/reminders/history${suffix}`);
  }

  /** 新增一条今天的定时提醒（HH:mm）。 */
  async addReminder(input: { time: string; text: string }): Promise<ReminderItem> {
    return this.versioned("POST", "/v1/reminders", input);
  }

  async deleteReminder(id: string): Promise<void> {
    await this.versioned("DELETE", `/v1/reminders/${encodeURIComponent(id)}`);
  }

  /** 右键集成：当前注册状态（四键计数 + 命令预览）。 */
  async getShellIntegration(): Promise<ShellIntegrationStatus> {
    return this.versioned("GET", "/v1/shell-integration");
  }

  /** 注册右键菜单四键（HKCU，免管理员；幂等）。 */
  async installShellIntegration(): Promise<ShellIntegrationStatus> {
    return this.versioned("POST", "/v1/shell-integration/install");
  }

  /** 移除右键菜单四键（幂等；菜单立即消失）。 */
  async uninstallShellIntegration(): Promise<ShellIntegrationStatus> {
    return this.versioned("POST", "/v1/shell-integration/uninstall");
  }

  /** ?shell=<id> 深链：读右键动作（search 时带 query）。 */
  async getShellAction(actionId: string): Promise<ShellAction> {
    return this.versioned("GET", `/v1/shell/actions/${encodeURIComponent(actionId)}`);
  }

  /** 消费右键动作：置为 consumed，防窗口刷新重复触发（幂等）。 */
  async consumeShellAction(actionId: string): Promise<ShellAction> {
    return this.versioned("POST", `/v1/shell/actions/${encodeURIComponent(actionId)}/consume`);
  }

  // ----------------------------------------------------------------- 保险箱

  async getVaultStatus(): Promise<VaultStatus> {
    return this.versioned("GET", "/v1/vault/status");
  }

  /** 首次设置密码（已设置过 → 400 VAULT_ALREADY_CONFIGURED），成功后自动解锁。 */
  async setupVault(password: string): Promise<VaultStatus> {
    return this.versioned("POST", "/v1/vault/setup", { password });
  }

  async unlockVault(password: string): Promise<VaultStatus> {
    return this.versioned("POST", "/v1/vault/unlock", { password });
  }

  async lockVault(): Promise<VaultStatus> {
    return this.versioned("POST", "/v1/vault/lock");
  }

  /** 改密后旧密码立即失效；内容不重加密（信封加密，只重包装数据密钥）。 */
  async changeVaultPassword(currentPassword: string, newPassword: string): Promise<VaultStatus> {
    return this.versioned("PUT", "/v1/vault/password", {
      current_password: currentPassword,
      new_password: newPassword,
    });
  }

  async listVaultEntries(parentId: string | null): Promise<VaultEntry[]> {
    const query = parentId ? `?parent_id=${encodeURIComponent(parentId)}` : "";
    const result = await this.versioned<{ items: VaultEntry[] }>(
      "GET", `/v1/vault/entries${query}`,
    );
    return result.items;
  }

  /** 全部目录的路径清单（移动对话框用）；excludeId 连同子树排除。 */
  async listVaultFolders(excludeId?: string): Promise<VaultFolderRef[]> {
    const query = excludeId ? `?exclude_id=${encodeURIComponent(excludeId)}` : "";
    const result = await this.versioned<{ items: VaultFolderRef[] }>(
      "GET", `/v1/vault/folders${query}`,
    );
    return result.items;
  }

  async createVaultFolder(parentId: string | null, name: string): Promise<VaultEntry> {
    return this.versioned("POST", "/v1/vault/folders", { parent_id: parentId, name });
  }

  async renameVaultEntry(id: string, name: string): Promise<VaultEntry> {
    return this.versioned("PATCH", `/v1/vault/entries/${encodeURIComponent(id)}`, { name });
  }

  async moveVaultEntry(id: string, parentId: string | null): Promise<VaultEntry> {
    return this.versioned("POST", `/v1/vault/entries/${encodeURIComponent(id)}/move`, {
      parent_id: parentId,
    });
  }

  async deleteVaultEntry(id: string): Promise<void> {
    try {
      await this.transport.request("DELETE", `/v1/vault/entries/${encodeURIComponent(id)}`);
    } catch (error) {
      throw userSafeError(error);
    }
  }

  /** 拖入/选择的文件内容直传服务端加密入库（multipart，不经 JSON 通道）。 */
  async uploadVaultFiles(files: File[], parentId: string | null): Promise<VaultUploadResult> {
    return uploadVaultFilesToService(files, parentId, storedToken() ?? "");
  }

}
