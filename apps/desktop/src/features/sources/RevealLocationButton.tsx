import { FolderOpen, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";

export interface RevealApi {
  getSourcePath(documentId: string): Promise<string>;
  revealInExplorer(path: string): Promise<void>;
}

// 搜索结果下的文件位置：显示完整路径，点击在资源管理器中定位文件。
// 路径照常显示；文件已被删除/移动时点击给出提示——导入后删除文件是正常用法。
export function RevealLocationButton({ api, documentId }: { api: RevealApi; documentId: string }) {
  const [path, setPath] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [alert, setAlert] = useState("");

  useEffect(() => {
    let active = true;
    api.getSourcePath(documentId)
      .then((resolved) => { if (active) setPath(resolved); })
      .catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [api, documentId]);

  useEffect(() => {
    if (!alert) return;
    const timer = window.setTimeout(() => setAlert(""), 5000);
    return () => window.clearTimeout(timer);
  }, [alert]);

  async function open() {
    if (!path) return;
    try {
      await api.revealInExplorer(path);
      setAlert("");
    } catch (openError) {
      setAlert(openError instanceof Error && openError.message ? openError.message : "这个文件已被移动或删除，无法打开。");
    }
  }

  if (failed || !path) {
    return null;
  }
  return (
    <>
      <button className="text-button file-location-link" onClick={open} title={`点击打开文件位置：${path}`} type="button">
        <FolderOpen aria-hidden="true" size={14} />
        <span className="file-location-path">{path}</span>
      </button>
      {alert && <span className="file-location-alert" role="alert"><TriangleAlert aria-hidden="true" size={13} />{alert}</span>}
    </>
  );
}
