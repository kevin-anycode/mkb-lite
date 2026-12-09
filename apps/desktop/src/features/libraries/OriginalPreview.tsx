import { useEffect, useRef, useState } from "react";
import { renderAsync } from "docx-preview";
import * as XLSX from "xlsx";

export type OriginalFormat = "pdf" | "docx" | "xlsx";

/** 按媒体类型/扩展名判断能否原格式预览，以及用哪种渲染方式。 */
export function originalFormatFor(mediaType: string, filename: string): OriginalFormat | null {
  const name = filename.toLowerCase();
  if (mediaType === "application/pdf" || name.endsWith(".pdf")) return "pdf";
  if (mediaType.includes("wordprocessingml") || name.endsWith(".docx")) return "docx";
  if (
    mediaType.includes("spreadsheetml") ||
    mediaType.includes("ms-excel") ||
    name.endsWith(".xlsx") ||
    name.endsWith(".xls")
  ) {
    return "xlsx";
  }
  return null;
}

async function fetchBuffer(url: string): Promise<ArrayBuffer> {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`file stream ${response.status}`);
  return response.arrayBuffer();
}

function renderWorkbook(buffer: ArrayBuffer): string {
  const workbook = XLSX.read(buffer, { type: "array" });
  return workbook.SheetNames.map((name) => {
    const table = XLSX.utils.sheet_to_html(workbook.Sheets[name]);
    return `<section class="xlsx-sheet"><h3>${name}</h3>${table}</section>`;
  }).join("");
}

/**
 * 原格式预览：PDF 用浏览器内置查看器，docx 用 docx-preview 渲染排版，
 * xlsx 用 SheetJS 渲染成表格。渲染失败时提示用「用系统程序打开」。
 */
export function OriginalPreview({ url, format }: { url: string; format: OriginalFormat }) {
  const [error, setError] = useState("");
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let cancelled = false;
    setError("");
    (async () => {
      try {
        if (format === "pdf") return; // iframe 由调用方直接渲染
        const buffer = await fetchBuffer(url);
        if (cancelled) return;
        const container = containerRef.current;
        if (!container) return;
        if (format === "docx") {
          container.innerHTML = "";
          await renderAsync(buffer, container, undefined, {
            inWrapper: true,
            ignoreLastRenderedPageBreak: true,
          });
        } else {
          container.innerHTML = renderWorkbook(buffer);
        }
      } catch {
        if (!cancelled) setError("原格式预览加载失败，请用「用系统程序打开」查看。");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [url, format]);

  if (format === "pdf") {
    return <iframe className="preview-frame" src={url} title="PDF 原格式预览" />;
  }
  return (
    <div className="preview-original">
      {error ? (
        <p className="preview-chunk">{error}</p>
      ) : (
        <div className="preview-original-body" ref={containerRef} data-format={format} />
      )}
    </div>
  );
}
