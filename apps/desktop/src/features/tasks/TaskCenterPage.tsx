import { CheckCircle2, Clock3, LoaderCircle, TriangleAlert, XCircle } from "lucide-react";
import { useEffect, useState } from "react";

import { Pagination } from "../../components/Pagination";
import { InfoHint } from "../../components/InfoHint";
import type { Job, JobPage, JobStatus } from "../../api/types";

export interface TaskApi {
  listJobs(page?: number, pageSize?: number): Promise<JobPage>;
  cancelJob(id: string): Promise<Job>;
}

const statusText: Record<JobStatus, string> = {
  PENDING: "等待导入",
  RUNNING: "正在导入",
  COMPLETED: "已完成",
  COMPLETED_WITH_ERRORS: "部分完成",
  CANCELLED: "已取消",
};

function StatusIcon({ status }: { status: JobStatus }) {
  if (status === "PENDING") return <Clock3 aria-hidden="true" />;
  if (status === "RUNNING") return <LoaderCircle aria-hidden="true" />;
  if (status === "COMPLETED") return <CheckCircle2 aria-hidden="true" />;
  if (status === "COMPLETED_WITH_ERRORS") return <TriangleAlert aria-hidden="true" />;
  return <XCircle aria-hidden="true" />;
}

export function TaskCenterPage({ api }: { api: TaskApi }) {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    let refreshTimer: ReturnType<typeof setTimeout> | undefined;
    async function refresh() {
      try {
        const jobPage = await api.listJobs(page, 10);
        if (!active) return;
        setJobs(jobPage.items);
        setTotal(jobPage.total);
        setError("");
        if (jobPage.items.some((job) => job.status === "PENDING" || job.status === "RUNNING")) {
          refreshTimer = setTimeout(() => void refresh(), 1000);
        }
      } catch {
        if (active) {
          setError("任务列表暂时无法读取。");
          refreshTimer = setTimeout(() => void refresh(), 2000);
        }
      }
    }
    void refresh();
    return () => {
      active = false;
      if (refreshTimer !== undefined) clearTimeout(refreshTimer);
    };
  }, [api, page]);

  async function cancel(job: Job) {
    try {
      const cancelled = await api.cancelJob(job.id);
      setJobs((items) => items.map((item) => item.id === cancelled.id ? cancelled : item));
    } catch {
      setError("任务取消失败，请稍后重试。" );
    }
  }

  return <div className="page-stack">
    <header className="workspace-header"><div><p className="eyebrow">后台处理</p><h1>任务中心</h1><InfoHint text="导入、索引等耗时操作在后台排队执行；可以关闭窗口，任务仍会在本机继续处理。" topic="tasks" /></div><span className="status-pill">{jobs.filter((job) => job.status === "PENDING" || job.status === "RUNNING").length} 个进行中</span></header>
    {error && <p className="inline-message error-message" role="alert">{error}</p>}
    <section className="task-panel" aria-label="导入任务">
      <div className="panel-heading"><h2>导入记录</h2><p>可以关闭窗口，任务仍会在本机继续处理。</p></div>
      {jobs.length === 0 ? <div className="detail-empty"><CheckCircle2 aria-hidden="true" /><h3>暂时没有任务</h3><p>从文件库导入文件后，进度会显示在这里。</p></div> : <div className="task-list">{jobs.map((job) => {
        const completed = job.succeeded_items + job.failed_items;
        const progress = job.total_items > 0 ? Math.round(completed / job.total_items * 100) : 0;
        return <article className="task-row" data-status={job.status} key={job.id}>
          <div className="task-status-icon"><StatusIcon status={job.status} /></div>
          <div className="task-main"><div className="task-title"><strong>文档导入</strong><span>{statusText[job.status]}</span></div><p>{job.status === "COMPLETED_WITH_ERRORS" ? `${job.succeeded_items} 成功，${job.failed_items} 失败` : job.total_items > 0 ? `${completed} / ${job.total_items} 个文件` : "正在扫描文件"}</p><div aria-label={`进度 ${progress}%`} className="progress-track" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress}><span style={{ width: `${progress}%` }} /></div></div>
          {job.status === "PENDING" && <button aria-label="取消等待中的导入" className="text-button" onClick={() => cancel(job)} type="button">取消</button>}
        </article>;
      })}</div>}
      {jobs.length > 0 && <Pagination itemLabel="个任务" onChange={setPage} page={page} pageSize={10} total={total} />}
    </section>
  </div>;
}
