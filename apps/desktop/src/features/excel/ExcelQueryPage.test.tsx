import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import { ExcelQueryPage, type ExcelApi } from "./ExcelQueryPage";
import type {
  ExcelQueryHistoryPage,
  ExcelQueryResult,
} from "../../api/types";

const filterResult: ExcelQueryResult = {
  kind: "filter",
  question: "金额大于 5000 的订单",
  file_name: "golden_orders.xlsx",
  sheet: "订单表",
  understood: true,
  columns: ["订单编号", "客户", "金额", "状态"],
  rows: [
    { row: 3, cells: { 订单编号: "SO-2026-002", 客户: "蓝鲸科技", 金额: 9600, 状态: "已完成" } },
    { row: 13, cells: { 订单编号: "SO-2026-012", 客户: "北方证券", 金额: 12000, 状态: "已完成" } },
  ],
  groups: [],
  matched_count: 2,
  summary: "共筛选出 2 行「金额 大于 5000」的数据；行号为 Excel 原表行号，可直接回到表格定位。",
  engine: "local",
  notice: null,
};

const aggregateResult: ExcelQueryResult = {
  kind: "aggregate",
  question: "按地区汇总金额",
  file_name: "golden_orders.xlsx",
  sheet: "订单表",
  understood: true,
  columns: ["地区", "金额"],
  rows: [],
  groups: [
    { key: "华东", value: 29100, count: 8 },
    { key: "华南", value: 30920, count: 5 },
  ],
  matched_count: 24,
  summary: "已按「地区」分组统计「金额」的总和，共 2 组，与在 Excel 中使用条件汇总的结果一致。",
  engine: "local",
  notice: null,
};

const unknownResult: ExcelQueryResult = {
  kind: "unknown",
  question: "今天天气怎么样",
  file_name: "golden_orders.xlsx",
  sheet: "订单表",
  understood: false,
  columns: ["订单编号", "地区", "金额"],
  rows: [],
  groups: [],
  matched_count: 0,
  summary: "无法理解这个问题。为了不给编造的数字，本次不作答。当前可用列：订单编号、地区、金额。",
  engine: "local",
  notice: null,
};

const unavailableResult: ExcelQueryResult = {
  kind: "unavailable",
  question: "按地区汇总金额",
  file_name: "golden_orders.xlsx",
  sheet: "订单表",
  understood: false,
  columns: ["订单编号", "地区", "金额"],
  rows: [],
  groups: [],
  matched_count: 0,
  summary: "本机问答模型暂不可用，无法理解表格问题。",
  engine: null,
  notice: "可在「设置 → 本机 AI」安装本地模型，或配置云端模型后重试。",
};

const emptyHistory: ExcelQueryHistoryPage = { items: [], total: 0, page: 1, page_size: 20 };

function buildApi(overrides: Partial<ExcelApi> = {}): ExcelApi {
  return {
    excelQuery: async () => filterResult,
    listExcelQueryHistory: async () => emptyHistory,
    ...overrides,
  };
}

/** 浏览器联调模式（jsdom 非内嵌浏览器检测测试环境一致）：粘贴路径提问。 */
async function ask(user: ReturnType<typeof userEvent.setup>, api: ExcelApi, question: string) {
  render(<ExcelQueryPage api={api} />);
  await user.type(screen.getByRole("textbox", { name: "工作簿路径" }), "C:/data/orders.xlsx");
  await user.type(screen.getByRole("textbox", { name: "问题" }), question);
  await user.click(screen.getByRole("button", { name: /查数/ }));
}

describe("ExcelQueryPage", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("runs a filter query and renders original row numbers", async () => {
    const user = userEvent.setup();
    const excelQuery = vi.fn(async () => filterResult);
    await ask(user, buildApi({ excelQuery }), "金额大于 5000 的订单");

    expect(excelQuery).toHaveBeenCalledWith("C:/data/orders.xlsx", "金额大于 5000 的订单");
    expect(await screen.findByText("共筛选出 2 行「金额 大于 5000」的数据；行号为 Excel 原表行号，可直接回到表格定位。")).toBeInTheDocument();
    expect(screen.getByText("筛选")).toBeInTheDocument();
    expect(screen.getByText("13")).toBeInTheDocument(); // Excel 原表行号
    expect(screen.getByText("SO-2026-012")).toBeInTheDocument();
    expect(screen.getByText("12000")).toBeInTheDocument();
  });

  it("renders aggregate groups aligned with SUMIF expectations", async () => {
    const user = userEvent.setup();
    await ask(user, buildApi({ excelQuery: async () => aggregateResult }), "按地区汇总金额");

    expect(await screen.findByText("汇总")).toBeInTheDocument();
    expect(screen.getByText("华东")).toBeInTheDocument();
    expect(screen.getByText("29100")).toBeInTheDocument();
    expect(screen.getByText("华南")).toBeInTheDocument();
    expect(screen.getByText("30920")).toBeInTheDocument();
  });

  it("shows an explicit cannot-understand message with column hints and no numbers", async () => {
    const user = userEvent.setup();
    await ask(user, buildApi({ excelQuery: async () => unknownResult }), "今天天气怎么样");

    expect(await screen.findByText("无法理解")).toBeInTheDocument();
    expect(screen.getByText(/为了不给编造的数字/)).toBeInTheDocument();
    expect(screen.queryByText("29100")).not.toBeInTheDocument();
  });

  it("surfaces unavailable state with install guidance instead of data", async () => {
    const user = userEvent.setup();
    await ask(user, buildApi({ excelQuery: async () => unavailableResult }), "按地区汇总金额");

    expect(await screen.findByText("模型不可用")).toBeInTheDocument();
    expect(screen.getByText(/安装本地模型/)).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("shows server notice text when present (multi-sheet / fallback info)", async () => {
    const user = userEvent.setup();
    const withNotice = { ...filterResult, notice: "工作簿包含 2 个工作表，本次只查询第一个「订单表」。" };
    await ask(user, buildApi({ excelQuery: async () => withNotice }), "金额大于 5000 的订单");

    expect(await screen.findByRole("note")).toHaveTextContent("只查询第一个");
  });

  it("shows an alert and keeps the form usable when the query fails", async () => {
    const user = userEvent.setup();
    await ask(
      user,
      buildApi({
        excelQuery: async () => {
          throw new Error("暂不支持旧版 .xls 格式，请先在 Excel 中另存为 .xlsx 再试。");
        },
      }),
      "问题",
    );

    expect(await screen.findByRole("alert")).toHaveTextContent("另存为 .xlsx");
    expect(screen.getByRole("button", { name: /查数/ })).toBeEnabled();
  });

  it("lists past queries in the history panel", async () => {
    const user = userEvent.setup();
    render(
      <ExcelQueryPage
        api={buildApi({
          listExcelQueryHistory: async () => ({
            items: [
              {
                id: "q-1",
                file_name: "golden_orders.xlsx",
                question: "按地区汇总金额",
                kind: "aggregate",
                sheet: "订单表",
                understood: true,
                summary: "已按「地区」分组统计「金额」的总和，共 4 组。",
                engine: "local",
                created_at: "2026-10-09T01:00:00Z",
              },
            ],
            total: 1,
            page: 1,
            page_size: 20,
          }),
        })}
      />,
    );

    expect(await screen.findByText("按地区汇总金额")).toBeInTheDocument();
    expect(screen.getByText("共 1 条")).toBeInTheDocument();
  });

  it("shows an empty invitation before any query", async () => {
    render(<ExcelQueryPage api={buildApi()} />);
    expect(await screen.findByText("选一个工作簿，用一句话查数")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /查数/ })).toBeDisabled();
  });
});
