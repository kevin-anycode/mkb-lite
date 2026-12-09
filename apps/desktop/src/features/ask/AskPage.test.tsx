import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { AskPage, type AskApi } from "./AskPage";

const noHistory = {
  listConversations: async () => ({ items: [], total: 0 }),
  getConversation: async () => { throw new Error("not used"); },
  deleteConversation: async () => undefined,
};

describe("AskPage", () => {
  it("shows a grounded answer and opens its citation", async () => {
    const user = userEvent.setup();
    const api: AskApi = {
      ...noHistory,
      listKnowledgeBases: async () => [{ id: "kb-1", name: "工作", color: "blue", created_at: "now", document_count: 1 }],
      ask: async () => ({ conversation_id: "c-1", answer: "付款期限是三十天。", status: "COMPLETED", citations: [{ document_id: "document-1", chunk_id: "chunk-1", locators: [{ kind: "paragraph", value: "12" }] }] }),
      getSource: async () => ({ document_id: "document-1", chunk_id: "chunk-1", filename: "合同.pdf", media_type: "application/pdf", text: "付款期限为三十天。", locators: [] }),
      getSourcePath: async () => "C:\\资料\\合同.pdf",
      revealInExplorer: async () => undefined,
      openSourceFile: async () => undefined,
    };
    render(<AskPage api={api} />);
    await screen.findByText("工作");
    await user.type(screen.getByRole("textbox", { name: "向资料提问" }), "付款期限是什么？");
    await user.click(screen.getByRole("button", { name: "发送问题" }));

    expect(await screen.findByText("付款期限是三十天。" )).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "引用 1，段落 12" }));
    expect(await screen.findByRole("complementary", { name: "原文查看器" })).toHaveTextContent("合同.pdf");
  });

  it("restores the latest conversation on open and supports fresh restart", async () => {
    const user = userEvent.setup();
    const api: AskApi = {
      listKnowledgeBases: async () => [{ id: "kb-1", name: "工作", color: "blue", created_at: "now", document_count: 1 }],
      listConversations: async () => ({
        items: [{ id: "c-7", title: "违约金是多少？", knowledge_base_ids: ["kb-1"], created_at: "2026-09-20T10:00:00Z", updated_at: "2026-09-20T10:05:00Z" }],
        total: 1,
      }),
      getConversation: async () => [
        { id: "m-1", conversation_id: "c-7", role: "user", content: "违约金是多少？", status: "COMPLETED", citations: [], created_at: "2026-09-20T10:00:00Z" },
        { id: "m-2", conversation_id: "c-7", role: "assistant", content: "违约金为合同总额的5%。", status: "COMPLETED", citations: [{ document_id: "document-1", chunk_id: "chunk-1", locators: [{ kind: "paragraph", value: "3" }] }], created_at: "2026-09-20T10:00:01Z" },
      ],
      deleteConversation: async () => undefined,
      ask: async () => ({ conversation_id: "c-8", answer: "新的回答。", status: "COMPLETED", citations: [] }),
      getSource: async () => ({ document_id: "document-1", chunk_id: "chunk-1", filename: "合同.pdf", media_type: "application/pdf", text: "违约金为5%。", locators: [] }),
      getSourcePath: async () => "C:\\资料\\合同.pdf",
      revealInExplorer: async () => undefined,
      openSourceFile: async () => undefined,
    };
    render(<AskPage api={api} />);

    // 打开页面即自动恢复最近一次对话，无需手动点历史。
    expect(await screen.findByText("违约金为合同总额的5%。")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "引用 1，段落 3" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "开始新对话" }));
    expect(screen.queryByText("违约金为合同总额的5%。")).toBeNull();
    expect(screen.getByText("直接询问你的资料")).toBeInTheDocument();
  });

  it("removes a conversation from the history list after deletion", async () => {
    const user = userEvent.setup();
    const api: AskApi = {
      listKnowledgeBases: async () => [{ id: "kb-1", name: "工作", color: "blue", created_at: "now", document_count: 1 }],
      listConversations: async () => ({
        items: [{ id: "c-7", title: "违约金是多少？", knowledge_base_ids: ["kb-1"], created_at: "2026-09-20T10:00:00Z", updated_at: "2026-09-20T10:05:00Z" }],
        total: 1,
      }),
      getConversation: async () => [],
      deleteConversation: async () => undefined,
      ask: async () => { throw new Error("not used"); },
      getSource: async () => { throw new Error("not used"); },
      getSourcePath: async () => "",
      revealInExplorer: async () => undefined,
      openSourceFile: async () => undefined,
    };
    render(<AskPage api={api} />);
    await screen.findByText("违约金是多少？");

    await user.click(screen.getByRole("button", { name: "删除对话 违约金是多少？" }));

    expect(await screen.findByText("提问之后，这里会保留你的每一次问答。")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "违约金是多少？" })).toBeNull();
  });

  it("presents refusal and model-unavailable states without invented citations", async () => {
    const user = userEvent.setup();
    const api: AskApi = {
      ...noHistory,
      listKnowledgeBases: async () => [{ id: "kb-1", name: "工作", color: "blue", created_at: "now", document_count: 1 }],
      ask: async () => ({ conversation_id: "c-1", answer: "现有资料不足以回答这个问题。", status: "REFUSED", citations: [] }),
      getSource: async () => { throw new Error("not used"); },
      getSourcePath: async () => "",
      revealInExplorer: async () => undefined,
      openSourceFile: async () => undefined,
    };
    render(<AskPage api={api} />);
    await screen.findByText("工作");
    await user.type(screen.getByRole("textbox", { name: "向资料提问" }), "董事长是谁？");
    await user.click(screen.getByRole("button", { name: "发送问题" }));
    expect(await screen.findByText("我只会依据你的资料作答，这次没有找到可靠依据。" )).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /引用/ })).toBeNull();
  });

  it("shows a recoverable message when the local service rejects a question", async () => {
    const user = userEvent.setup();
    const api: AskApi = {
      ...noHistory,
      listKnowledgeBases: async () => [{ id: "kb-1", name: "工作", color: "blue", created_at: "now", document_count: 0 }],
      ask: async () => { throw new Error("资料仍在导入，请稍后再试。"); },
      getSource: async () => { throw new Error("not used"); },
      getSourcePath: async () => "",
      revealInExplorer: async () => undefined,
      openSourceFile: async () => undefined,
    };
    render(<AskPage api={api} />);
    await screen.findByText("工作");
    await user.type(screen.getByRole("textbox", { name: "向资料提问" }), "你好呀");
    await user.click(screen.getByRole("button", { name: "发送问题" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("资料仍在导入，请稍后再试。");
    expect(screen.getByRole("button", { name: "发送问题" })).toBeEnabled();
  });
});
