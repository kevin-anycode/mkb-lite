# MKB 本地模型评估记录

日期：2026-09-23  
目标平台：Windows 10/11、16GB 内存、CPU-only 仍可完成核心流程。

## 结论

首版选择 `Qwen/Qwen3-4B-GGUF` 的 `Q4_K_M` 量化作为本地问答模型，选择
FastEmbed 的 `BAAI/bge-small-zh-v1.5` 作为中文向量模型。两者均可离线运行，
许可证允许随产品再分发，且在本机 10,000 文档验证中通过全部质量和性能门槛。

**2026-11-10 更新**：问答模型升级为官方 2507 重训版
`Qwen3-4B-Instruct-2507`（`Q4_K_M`，2,497,281,120 bytes，SHA-256
`3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597`，
镜像 `unsloth/Qwen3-4B-Instruct-2507-GGUF`，与 Qwen 官方权重逐位一致）。
该版本仅保留非思考模式（与 MKB temp=0 + json_object 管线天然匹配），
官方基准 GPQA 41.7→62.0、AIME25 19.1→47.4、Arena-Hard v2 9.5→43.4、
创意写作 53.6→83.5，体积与原版基本持平。嵌入模型维持 bge-small-zh-v1.5
不变（fastembed ≤100MB 中文档位仍无更优者）。

正式安装器必须展示第三方许可证，并校验下表中的 SHA-256；验证脚本本身不联网下载。

## 聊天模型候选

| 候选 | 上游与许可证 | 文件/内存 | 哈希与实测 | 决策 |
|---|---|---|---|---|
| Qwen3-4B GGUF Q4_K_M | [Qwen 官方仓库](https://huggingface.co/Qwen/Qwen3-4B-GGUF/tree/main)，Apache-2.0 | 2,497,280,256 bytes；本机 `llama-server` 峰值 5,321,277,440 bytes（4K 上下文、8 线程） | SHA-256 `7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5`；Top-10 100%，引用支持 100%，无证据错误作答 0% | **选择**。允许再分发，质量达标且为 16GB 机器保留足够系统余量。 |
| Qwen3-8B GGUF Q4_K_M | [Qwen 官方仓库](https://huggingface.co/Qwen/Qwen3-8B-GGUF/tree/main)，Apache-2.0 | 5,027,783,488 bytes；预计进程内存约 9–11GB（按模型、KV cache 与运行时开销估算） | 上游 LFS SHA-256 `d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785`；未下载、未进入基线实测 | **不选首版**。许可证可再分发，但在 16GB 基线上的内存余量和离线安装包体积不理想；保留为以后可选高质量模型。 |

## Embedding 候选

| 候选 | 上游与许可证 | 文件/内存 | 哈希与实测 | 决策 |
|---|---|---|---|---|
| BAAI/bge-small-zh-v1.5（FastEmbed ONNX） | [FastEmbed 支持列表](https://qdrant.github.io/fastembed/examples/Supported_Models/)，MIT | 官方表列约 0.090GB；本次缓存逻辑大小 285,226,213 bytes（含缓存重复项） | ONNX SHA-256 `1294ea4b6331115a353d81f96b85e8c8d7fdcc284453d5b2fab5b016230aad38`；10,000 文档 Top-10 100%，精确字段 100%，P95 9.91ms | **选择**。中文专用、体积小、CPU 运行稳定，允许再分发。 |
| sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 | [FastEmbed 支持列表](https://qdrant.github.io/fastembed/examples/Supported_Models/)，Apache-2.0 | 官方表列约 0.220GB；预计运行内存低于 1GB | 上游 safetensors SHA-256 `eaa086f0ffee582aeb45b36e34cdd1fe2d6de2bef61f8a559a1bbc9bd955917b`；未进入基线实测 | **后备**。许可证可再分发且支持多语言，但首版中文场景下体积更大，已选模型已经通过全部门槛。 |

## 基线配置与结果

- llama.cpp：Windows x64 CPU 构建 `b10981`，`llama-server.exe` SHA-256
  `ac50ff262975f8f87a2b0855ae58562e3b36ef197f570c4aab5d33005a9ab3e3`。
- 模型：Qwen3-4B Q4_K_M，4K 上下文，8 CPU 线程，GPU offload 为 0。
- Embedding：BAAI/bge-small-zh-v1.5，FastEmbed/ONNX Runtime CPU。
- 质量集：30 份可再分发测试文档、50 个查询；性能集扩展至 10,000 份文档，扩展样本不参与质量标签统计。
- 结果文件：`artifacts/reports/validation-20260923-083050.json` 及同名 Markdown。
- 结果：Top-10 命中率 100%，精确字段成功率 100%，引用支持准确率 100%，
  无证据错误作答率 0%，10,000 文档热搜索 P95 9.91ms。
- 资源：索引构建 28.36 秒，索引 32,507,194 bytes，知识服务峰值
  829,771,776 bytes，llama.cpp 峰值 5,321,277,440 bytes。
- 安全复测：在把实际检索的干扰片段交给模型时，未设相关性门控的版本出现 70% 无依据
  回答；加入语义相关性门控后，同一测试降至 0%。失败证据保存在
  `artifacts/reports/validation-20260923-082209.json`。

## 再现方式

将经过哈希校验的本地文件分别放在 `artifacts/llama/llama-server.exe`、
`artifacts/models/chat.gguf` 和 `artifacts/models/embeddings/`，然后运行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/run-validation.ps1 -GenerateDocuments 10000
```

脚本只监听 `127.0.0.1`，随机选择端口，60 秒内等待健康检查，并在成功或失败时都终止
子进程。模型或可执行文件位于 `artifacts/` 之外时会拒绝运行。
