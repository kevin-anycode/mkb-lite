from __future__ import annotations

import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE_URL = "http://127.0.0.1:1420"
VIEWPORTS = ((1024, 700), (1280, 720), (1440, 900), (1920, 1080))
THEMES = ("云杉蓝", "纸张暖色", "深夜蓝", "高对比度")
TYPE_SCALES = (100, 125, 150)
TAURI_MOCK = r"""
window.__TAURI_INTERNALS__ = {
  invoke: async (command, args) => {
    if (command === "start_local_service") return { state: "READY", port: 43123 };
    if (command === "plugin:dialog|open") return "C:\\Documents\\MKB";
    if (command !== "api_request") throw new Error(`Unexpected command: ${command}`);
    const request = args.request;
    const path = request.path;
    const versioned = (data) => ({ schema_version: 1, data });
    if (path === "/v1/knowledge-bases") return versioned([{
      id: "kb-1", name: "个人资料", color: "spruce",
      created_at: "2026-09-23T00:00:00Z", document_count: 1
    }]);
    if (path.includes("/documents")) return versioned({
      items: [{ id: "doc-1", knowledge_base_id: "kb-1", filename: "项目计划.pdf",
        media_type: "application/pdf", size_bytes: 1024, modified_ns: 1,
        status: "READY", updated_at: "2026-09-23T00:00:00Z" }],
      total: 1, page: 1, page_size: 20
    });
    if (path === "/v1/imports") return versioned({
      id: "job-1", knowledge_base_id: "kb-1", status: "PENDING",
      total_items: 1, succeeded_items: 0, failed_items: 0
    });
    if (path === "/v1/search") return versioned({
      items: [{ chunk_id: "chunk-1", document_id: "doc-1", knowledge_base_id: "kb-1",
        filename: "项目计划.pdf", highlighted_snippet: "第一阶段在十月完成。",
        locators: [{ kind: "page", value: "3" }], score: 0.9, match_kind: "exact" }],
      total: 1, page: 1, page_size: 20, semantic_available: false
    });
    if (path === "/v1/ask") return versioned({
      conversation_id: "conversation-1", answer: "第一阶段计划在十月完成。",
      status: "COMPLETED", citations: [{ chunk_id: "chunk-1", document_id: "doc-1",
        locators: [{ kind: "page", value: "3" }] }]
    });
    if (path === "/v1/sources/doc-1/chunk-1") return versioned({
      document_id: "doc-1", chunk_id: "chunk-1", filename: "项目计划.pdf",
      media_type: "application/pdf", text: "第一阶段在十月完成。",
      locators: [{ kind: "page", value: "3" }]
    });
    if (path === "/v1/sources/doc-1/path") {
      return versioned({ path: "C:\\Documents\\项目计划.pdf" });
    }
    throw new Error(`Unexpected API route: ${request.method} ${path}`);
  },
  transformCallback: () => 1,
  unregisterCallback: () => {},
  convertFileSrc: (path) => path
};
"""


def main() -> int:
    artifacts = Path(sys.argv[1] if len(sys.argv) > 1 else ".artifacts/ui-acceptance")
    axe_script = Path(__file__).parents[1] / "apps/desktop/node_modules/axe-core/axe.min.js"
    artifacts.mkdir(parents=True, exist_ok=True)
    checks: list[dict[str, object]] = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1360, "height": 860})
        page.add_init_script(TAURI_MOCK)
        console_errors: list[str] = []
        page.on(
            "console",
            lambda message: (
                console_errors.append(message.text) if message.type == "error" else None
            ),
        )
        page.goto(BASE_URL, wait_until="domcontentloaded", timeout=60_000)
        page.get_by_role("heading", name="欢迎使用 MKB").wait_for(timeout=30_000)

        page.get_by_role("button", name="继续").click()
        page.get_by_role("button", name="稍后再导入").click()
        page.get_by_role("button", name="开始使用").click()

        page.get_by_role("button", name="文件库").click()
        page.get_by_role("heading", name="个人资料").wait_for()
        page.get_by_role("button", name="导入文件夹").click()
        page.get_by_text("已加入导入队列", exact=False).wait_for()

        page.get_by_role("button", name="搜索").click()
        page.locator("#document-search").fill("第一阶段")
        page.locator(".search-form").get_by_role("button", name="搜索").click()
        page.get_by_text("当前使用关键词搜索", exact=False).wait_for()
        page.get_by_role("button", name="查看项目计划.pdf的原文").click()
        source_inspector = page.get_by_role("complementary", name="原文查看器")
        source_inspector.wait_for()
        source_inspector.get_by_text("第一阶段在十月完成。", exact=True).wait_for()
        page.get_by_role("button", name="关闭原文查看器").click()

        page.get_by_role("button", name="AI 问答").click()
        page.locator("#ask-input").fill("第一阶段何时完成？")
        page.get_by_role("button", name="发送问题").click()
        page.get_by_text("第一阶段计划在十月完成。", exact=True).wait_for()
        page.locator(".citation-button").click()
        page.get_by_role("complementary", name="原文查看器").wait_for()
        page.get_by_role("button", name="关闭原文查看器").click()

        page.get_by_role("button", name="设置").click()
        page.get_by_role("heading", name="设置", exact=True).wait_for()

        for width, height in VIEWPORTS:
            page.set_viewport_size({"width": width, "height": height})
            for theme in THEMES:
                page.get_by_text(theme, exact=True).click()
                for scale in TYPE_SCALES:
                    page.locator("#type-scale").select_option(str(scale))
                    has_overflow = page.evaluate(
                        "document.documentElement.scrollWidth > "
                        "document.documentElement.clientWidth"
                    )
                    selected = page.locator(
                        ".theme-option[data-selected='true'] strong"
                    ).inner_text()
                    checks.append(
                        {
                            "viewport": f"{width}x{height}",
                            "theme": theme,
                            "scale": scale,
                            "selected": selected,
                            "horizontal_overflow": has_overflow,
                        }
                    )

        page.set_viewport_size({"width": 1360, "height": 860})
        page.screenshot(path=str(artifacts / "settings-high-contrast-150.png"), full_page=True)
        persisted = page.evaluate("JSON.parse(localStorage.getItem('mkb.appearance.v1'))")
        page.reload(wait_until="domcontentloaded")
        page.get_by_role("heading", name="搜索", exact=True).wait_for()
        persisted_theme = page.evaluate("document.documentElement.dataset.theme")
        page.add_script_tag(path=str(axe_script))
        axe_result = page.evaluate(
            "axe.run(document, { runOnly: { type: 'tag', "
            "values: ['wcag2a', 'wcag2aa'] } })"
        )
        accessibility_violations = [
            {"id": violation["id"], "impact": violation["impact"]}
            for violation in axe_result["violations"]
        ]
        browser.close()

    report = {
        "checks": checks,
        "console_errors": console_errors,
        "persisted": persisted,
        "persisted_theme_after_restart": persisted_theme,
        "accessibility_violations": accessibility_violations,
        "passed": all(
            item["theme"] == item["selected"] and not item["horizontal_overflow"] for item in checks
        )
        and persisted_theme == "high-contrast"
        and not accessibility_violations
        and not console_errors,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
