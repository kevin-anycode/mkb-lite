import { ApiError, MkbClient, type DesktopTransport } from "./client";

class RecordingTransport implements DesktopTransport {
  calls: Array<{ method: string; path: string; body?: unknown }> = [];
  response: unknown = { schema_version: 1, data: [] };

  async request<T>(method: string, path: string, body?: unknown): Promise<T> {
    this.calls.push({ method, path, body });
    return this.response as T;
  }
}

describe("MkbClient", () => {
  it("uses the desktop transport without exposing an install token", async () => {
    const transport = new RecordingTransport();
    transport.response = {
      schema_version: 1,
      data: [{ id: "kb-1", name: "工作", color: "blue", document_count: 3 }],
    };
    const client = new MkbClient(transport);

    const libraries = await client.listKnowledgeBases();

    expect(libraries[0].name).toBe("工作");
    expect(transport.calls).toEqual([{ method: "GET", path: "/v1/knowledge-bases", body: undefined }]);
    expect(JSON.stringify(client)).not.toContain("token");
  });

  it("sends typed search filters and pagination", async () => {
    const transport = new RecordingTransport();
    transport.response = {
      schema_version: 1,
      data: { items: [], total: 0, page: 2, page_size: 10, semantic_available: false },
    };
    const client = new MkbClient(transport);

    await client.search({
      query: "合同",
      knowledge_base_ids: ["kb-1"],
      media_types: ["application/pdf"],
      page: 2,
      page_size: 10,
    });

    expect(transport.calls[0]).toEqual({
      method: "POST",
      path: "/v1/search",
      body: {
        query: "合同",
        knowledge_base_ids: ["kb-1"],
        media_types: ["application/pdf"],
        page: 2,
        page_size: 10,
      },
    });
  });

  it("maps local authorization failures to a user-safe error", async () => {
    const transport: DesktopTransport = {
      request: async () => {
        throw { code: "UNAUTHORIZED", message: "internal token mismatch", retryable: false };
      },
    };
    const client = new MkbClient(transport);

    await expect(client.listKnowledgeBases()).rejects.toEqual(
      new ApiError("UNAUTHORIZED", "本机服务授权已失效，请重启应用。", false),
    );
  });

  it("creates, renames, and deletes a knowledge base", async () => {
    const transport = new RecordingTransport();
    transport.response = {
      schema_version: 1,
      data: { id: "kb-1", name: "工作", color: "spruce", created_at: "now", document_count: 0 },
    };
    const client = new MkbClient(transport);

    await client.createKnowledgeBase("工作", "spruce");
    await client.renameKnowledgeBase("kb-1", "工作资料");
    transport.response = null;
    await client.deleteKnowledgeBase("kb-1");

    expect(transport.calls).toEqual([
      { method: "POST", path: "/v1/knowledge-bases", body: { name: "工作", color: "spruce" } },
      { method: "PATCH", path: "/v1/knowledge-bases/kb-1", body: { name: "工作资料" } },
      { method: "DELETE", path: "/v1/knowledge-bases/kb-1", body: undefined },
    ]);
  });

  it("enqueues imports and reads paged jobs", async () => {
    const transport = new RecordingTransport();
    transport.response = {
      schema_version: 1,
      data: {
        id: "job-1",
        knowledge_base_id: "kb-1",
        status: "PENDING",
        total_items: 2,
        succeeded_items: 0,
        failed_items: 0,
      },
    };
    const client = new MkbClient(transport);

    const job = await client.enqueueImport("kb-1", ["C:\\Docs\\a.pdf", "C:\\Docs\\b.docx"], true);
    expect(job.status).toBe("PENDING");

    transport.response = {
      schema_version: 1,
      data: { items: [job], total: 1, page: 2, page_size: 10 },
    };
    await client.listJobs(2, 10);
    await client.cancelJob("job-1");

    expect(transport.calls).toEqual([
      {
        method: "POST",
        path: "/v1/imports",
        body: {
          knowledge_base_id: "kb-1",
          paths: ["C:\\Docs\\a.pdf", "C:\\Docs\\b.docx"],
          recursive: true,
          managed_copy: false,
        },
      },
      { method: "GET", path: "/v1/jobs?page=2&page_size=10", body: undefined },
      { method: "POST", path: "/v1/jobs/job-1/cancel", body: undefined },
    ]);
  });

  it("reads paged documents for a knowledge base", async () => {
    const transport = new RecordingTransport();
    transport.response = {
      schema_version: 1,
      data: { items: [], total: 0, page: 1, page_size: 20 },
    };
    const client = new MkbClient(transport);

    await client.listDocuments("kb with spaces", 1, 20);

    expect(transport.calls[0]).toEqual({
      method: "GET",
      path: "/v1/knowledge-bases/kb%20with%20spaces/documents?page=1&page_size=20",
      body: undefined,
    });
  });

  it("asks with conversation continuity and reads cited source text", async () => {
    const transport = new RecordingTransport();
    transport.response = {
      schema_version: 1,
      data: {
        conversation_id: "conversation-1",
        answer: "付款期限是三十天。",
        status: "COMPLETED",
        citations: [{ chunk_id: "chunk-1", document_id: "document-1", locators: [] }],
      },
    };
    const client = new MkbClient(transport);

    await client.ask("付款期限是什么？", ["kb-1"], "conversation-1");
    transport.response = {
      schema_version: 1,
      data: { document_id: "document-1", chunk_id: "chunk-1", filename: "合同.pdf", media_type: "application/pdf", text: "付款期限为三十天。", locators: [] },
    };
    await client.getSource("document-1", "chunk-1");
    transport.response = { schema_version: 1, data: { path: "C:\\资料\\合同.pdf" } };
    await client.getSourcePath("document-1");

    expect(transport.calls).toEqual([
      { method: "POST", path: "/v1/ask", body: { question: "付款期限是什么？", knowledge_base_ids: ["kb-1"], conversation_id: "conversation-1" } },
      { method: "GET", path: "/v1/sources/document-1/chunk-1", body: undefined },
      { method: "GET", path: "/v1/sources/document-1/path", body: undefined },
    ]);
  });

  it("manages local AI through fixed safe operations", async () => {
    const transport = new RecordingTransport();
    transport.response = {
      schema_version: 1,
      data: {
        profiles: [],
        recommendation_reason: "均衡模式适合这台电脑。",
        install_allowed: true,
        free_disk_bytes: 20_000_000_000,
      },
    };
    const client = new MkbClient(transport);

    await client.getModelCatalog();
    transport.response = {
      schema_version: 1,
      data: { status: "NOT_INSTALLED", profile: null, bytes_downloaded: 0, bytes_total: 0, component_label: null, error_code: null, error_message: null, ai_available: false },
    };
    await client.getModelInstallation();
    await client.startModelInstallation("BALANCED");
    await client.pauseModelInstallation();
    await client.resumeModelInstallation();
    await client.retryModelInstallation();

    expect(transport.calls).toEqual([
      { method: "GET", path: "/v1/model-catalog", body: undefined },
      { method: "GET", path: "/v1/model-installation", body: undefined },
      { method: "POST", path: "/v1/model-installation/start", body: { profile: "BALANCED" } },
      { method: "POST", path: "/v1/model-installation/pause", body: undefined },
      { method: "POST", path: "/v1/model-installation/resume", body: undefined },
      { method: "POST", path: "/v1/model-installation/retry", body: undefined },
    ]);
  });

  it("fetches provider model list with optional unsaved form values", async () => {
    const transport = new RecordingTransport();
    transport.response = { schema_version: 1, data: { items: ["glm-4-flash", "glm-4.5"] } };
    const client = new MkbClient(transport);

    const models = await client.listCloudModels({
      baseUrl: "https://open.bigmodel.cn/api/paas/v4",
      apiKey: "sk-form",
    });

    expect(models).toEqual(["glm-4-flash", "glm-4.5"]);
    expect(transport.calls).toEqual([
      {
        method: "POST",
        path: "/v1/cloud-model/models",
        body: { base_url: "https://open.bigmodel.cn/api/paas/v4", api_key: "sk-form" },
      },
    ]);
  });

  it("manages shell integration and consumes shell actions through versioned endpoints", async () => {
    const transport = new RecordingTransport();
    transport.response = {
      schema_version: 1,
      data: {
        installed: true,
        keys_present: 4,
        keys_total: 4,
        script_path: "C:/MKB/mkb-shell.ps1",
        script_found: true,
        exe_path: "C:/MKB/mkb-service.exe",
        labels: ["加入文件库", "用 MKB 搜索内容"],
        command_preview: "powershell.exe",
      },
    };
    const client = new MkbClient(transport);

    await client.getShellIntegration();
    await client.installShellIntegration();
    const installed = (transport.response as { data: Record<string, unknown> }).data;
    transport.response = { schema_version: 1, data: { ...installed, installed: false, keys_present: 0 } };
    await client.uninstallShellIntegration();
    transport.response = {
      schema_version: 1,
      data: { id: "act-1", kind: "search", status: "pending", job_id: null, query: "季度报告", paths: ["C:/docs/季度报告.pdf"] },
    };
    await client.getShellAction("act-1");
    transport.response = {
      schema_version: 1,
      data: { id: "act-1", kind: "search", status: "consumed", job_id: null, query: "季度报告", paths: ["C:/docs/季度报告.pdf"] },
    };
    const consumed = await client.consumeShellAction("act-1");

    expect(consumed.status).toBe("consumed");
    expect(transport.calls).toEqual([
      { method: "GET", path: "/v1/shell-integration", body: undefined },
      { method: "POST", path: "/v1/shell-integration/install", body: undefined },
      { method: "POST", path: "/v1/shell-integration/uninstall", body: undefined },
      { method: "GET", path: "/v1/shell/actions/act-1", body: undefined },
      { method: "POST", path: "/v1/shell/actions/act-1/consume", body: undefined },
    ]);
  });
});