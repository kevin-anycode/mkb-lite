import { ChevronLeft, ChevronRight } from "lucide-react";

export interface PaginationProps {
  page: number;
  pageSize: number;
  total: number;
  onChange(page: number): void;
  itemLabel?: string;
}

export function Pagination({ page, pageSize, total, onChange, itemLabel = "条" }: PaginationProps) {
  const pageCount = Math.max(1, Math.ceil(total / Math.max(1, pageSize)));
  if (total === 0 || pageCount <= 1) return null;

  const from = (page - 1) * pageSize + 1;
  const to = Math.min(page * pageSize, total);

  return (
    <nav aria-label="分页" className="pagination-bar">
      <button
        aria-label="上一页"
        className="icon-button"
        disabled={page <= 1}
        onClick={() => onChange(page - 1)}
        type="button"
      >
        <ChevronLeft aria-hidden="true" size={17} />
      </button>
      <span aria-live="polite">
        第 {from}–{to} {itemLabel}，共 {total} {itemLabel} · 第 {page} / {pageCount} 页
      </span>
      <button
        aria-label="下一页"
        className="icon-button"
        disabled={page >= pageCount}
        onClick={() => onChange(page + 1)}
        type="button"
      >
        <ChevronRight aria-hidden="true" size={17} />
      </button>
    </nav>
  );
}
