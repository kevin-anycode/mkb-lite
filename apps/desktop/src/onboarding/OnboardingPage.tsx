import { Check, FileText, FolderOpen, Gauge, ShieldCheck, Sparkles } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { ModelCatalog } from "../api/types";
import { InfoHint } from "../components/InfoHint";

type ExperienceMode = "fast" | "balanced" | "quality";

interface OnboardingPageProps {
  onPickFiles: () => Promise<boolean>;
  onPickDirectory: () => Promise<boolean>;
  onComplete: (mode: ExperienceMode) => Promise<void> | void;
  getModelCatalog?: () => Promise<ModelCatalog>;
}

const modes = [
  { id: "fast", title: "快速", detail: "占用更少，适合日常查找", icon: Gauge },
  { id: "balanced", title: "均衡", detail: "速度和效果兼顾，推荐选择", icon: ShieldCheck },
  { id: "quality", title: "高质量", detail: "回答更细致，需要更多电脑资源", icon: Sparkles },
] as const;

export function OnboardingPage({
  onPickFiles,
  onPickDirectory,
  onComplete,
  getModelCatalog,
}: OnboardingPageProps) {
  const [step, setStep] = useState(1);
  const [mode, setMode] = useState<ExperienceMode>("balanced");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [availableModes, setAvailableModes] = useState<ExperienceMode[]>(["fast", "balanced"]);
  const directoryButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (step === 2) directoryButton.current?.focus();
  }, [step]);

  useEffect(() => {
    if (!getModelCatalog) return;
    let active = true;
    getModelCatalog().then((catalog) => {
      if (!active || catalog.profiles.length === 0) return;
      const available = catalog.profiles.filter((profile) => profile.available)
        .map((profile) => profile.profile.toLowerCase() as ExperienceMode);
      setAvailableModes(available);
      const recommended = catalog.profiles.find((profile) => profile.recommended && profile.available);
      if (recommended) setMode(recommended.profile.toLowerCase() as ExperienceMode);
    }).catch(() => undefined);
    return () => { active = false; };
  }, [getModelCatalog]);

  async function pick(action: () => Promise<boolean>) {
    setBusy(true);
    setError("");
    try {
      if (await action()) setStep(3);
    } catch {
      setError("导入任务没有提交成功，请重试，或稍后在文件库中导入。");
    } finally {
      setBusy(false);
    }
  }

  async function finish() {
    setBusy(true);
    setError("");
    try {
      await onComplete(mode);
      localStorage.setItem("mkb.onboarding.complete", "true");
      localStorage.setItem("mkb.experience-mode", mode);
    } catch {
      setError("设置暂时没有完成，请重试。");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="onboarding-shell">
      <section className="onboarding-card" aria-live="polite">
        <div className="onboarding-progress" aria-label={`第 ${step} 步，共 3 步`}>
          {[1, 2, 3].map((item) => (
            <span data-current={item === step} data-complete={item < step} key={item} />
          ))}
        </div>

        {step === 1 && (
          <>
            <p className="eyebrow">只在这台电脑上处理</p>
            <h1>欢迎使用 MKB</h1>
            <p className="onboarding-lead">选择适合你的使用方式，以后可以在设置中更改。<InfoHint text="档位影响回答速度与质量；模型在后台下载，期间可以先导入资料和搜索。" topic="experience-mode" /></p>
            <fieldset className="mode-grid">
              <legend className="sr-only">使用方式</legend>
              {modes.map(({ id, title, detail, icon: Icon }) => (
                <label className="mode-card" data-selected={mode === id} data-disabled={!availableModes.includes(id)} key={id}>
                  <input
                    checked={mode === id}
                    disabled={!availableModes.includes(id)}
                    name="experience-mode"
                    onChange={() => setMode(id)}
                    type="radio"
                  />
                  <span className="mode-icon"><Icon aria-hidden="true" size={20} /></span>
                  <strong>{title}</strong>
                  <span>{detail}</span>
                </label>
              ))}
            </fieldset>
            <button className="primary-button" onClick={() => setStep(2)} type="button">继续</button>
          </>
        )}

        {step === 2 && (
          <>
            <p className="eyebrow">第一个文件库</p>
            <h1>选择你的资料</h1>
            <p className="onboarding-lead">可以选择整个文件夹，也可以先导入几个文件体验。</p>
            <div className="import-options">
              {error && <p className="inline-message error-message" role="alert">{error}</p>}
              <button
                className="import-option"
                disabled={busy}
                onClick={() => void pick(onPickDirectory)}
                ref={directoryButton}
                type="button"
              >
                <FolderOpen aria-hidden="true" />
                <span><strong>选择文件夹</strong><small>自动整理文件夹中的支持格式</small></span>
              </button>
              <button className="import-option" disabled={busy} onClick={() => void pick(onPickFiles)} type="button">
                <FileText aria-hidden="true" />
                <span><strong>选择文件</strong><small>支持一次选择多个文档</small></span>
              </button>
            </div>
            <button className="text-button" onClick={() => setStep(3)} type="button">稍后再导入</button>
          </>
        )}

        {step === 3 && (
          <>
            <span className="success-icon"><Check aria-hidden="true" /></span>
            <p className="eyebrow">设置完成</p>
            <h1>资料已准备好</h1>
            <p className="onboarding-lead">你可以搜索原文，也可以直接提问并查看引用出处。</p>
            {error && <p className="inline-message error-message" role="alert">{error}</p>}
            <div className="example-question">试试：这批资料中有哪些重要日期？</div>
            <button className="primary-button" disabled={busy} onClick={() => void finish()} type="button">开始使用</button>
          </>
        )}
      </section>
    </main>
  );
}
