# Colab L4 + Qwen3-TTS-1.7B-Base + vLLM-Omni 0.34.0 批量配音系统

本目录提供一套与现有 **FishAudioZIPStudio** (`scripts/fish_audio_only.py`) 及下游 **FinanceVideoStudio** (`scripts/pipeline/stages.py:import_precomputed_tts`) **100% 兼容**的 Colab L4 批量配音工程方案，用于高效生产 19 个英文 YouTube 频道口播音频。

## 文件清单

| 文件 | 作用 |
| --- | --- |
| `colab_tts_core.py` | 核心引擎（YAML 配置生成、GPU 进程清理、ICL 音色注册、长度均衡交错调度、Continuous Batching 并发合成、WAV 质检与抢占重试、Google Drive 实时断点落盘、Fish 兼容 ZIP 打包与验收） |
| `ColabTTSZIPStudio.ipynb` | 批量生产主 Notebook：ZIP 预检 → 跨 ZIP Continuous Batching (`C=92`) → 音频 QA & 重试 → Drive 断点续传 → 自动打包兼容 ZIP |
| `VoiceBankStudio.ipynb` | 音色库配套 Notebook：① 3~120s 授权干声规范化（5~15s 为短母带基准，长母带效果需实测）与 `ref_text` 入库校对；② `Qwen3-TTS-12Hz-1.7B-VoiceDesign` 原创 19 频道 10s 母带抽卡与一键入库 |

## 已锁定生产基准（Colab L4, 22.5 GB VRAM, 2.73 CU/h）

- **主力模型**：`Qwen/Qwen3-TTS-12Hz-1.7B-Base`（单服务常驻，启动时一次性注册全部 19 频道母带，ICL 满血克隆）
- **推理配置**：基于内置 `qwen3_tts_fused_single_gpu.yaml`，仅将 `gpu_memory_utilization` 从 `0.5` 调整为 `0.72`（严格保持 `enable_prefix_caching: false`）
- **客户端并发**：默认 `C = 92`（推荐 64~96），显式设置 `HTTPAdapter(pool_connections=C+16, pool_maxsize=C+16)`
- **实测产量**：`C=96` 达 **80.64x = 29.54 h/CU**（Peak 14.79 GB / 22.5 GB）

## Google Drive 推荐目录结构

```text
/content/drive/MyDrive/ColabTTS/
├── voices/                      # 19 频道母带：<voice_id>.wav + <voice_id>.txt (+ voice_bank.json)
├── input_zips/                  # 待配音 ZIP（推荐按 <voice_id>/ 子文件夹分频道放置）
│   ├── us_stocks_analyst/
│   │   ├── ep01.zip
│   │   └── ep02.zip
│   └── future_signals_tech/
│       └── ep01.zip
├── output_zips/                 # 成品 ZIP（自动保留原始子目录与原包字节，附加 tts/）
└── work/                        # 逐 Slide 实时缓存、checkpoint.json、failed_segments.json
```

## 与 FishAudioZIPStudio / FinanceVideoStudio 100% 兼容说明

- **输入兼容**：支持 Style 3 完整 ZIP、嵌套目录 ZIP、纯口播 TXT/MD ZIP、可选 `fish_pronunciation.json` 与 `metadata.json`，自动忽略 `__MACOSX` / `._*` / `.DS_Store`，拒绝覆写已包含 `tts/` 的输入包。
- **文本处理**：发送给 Qwen3-TTS Base 前自动剥离 Fish 语气标签 `[...]` 与 Markdown 格式并保留自然英文拼写，同时在 `manifest.json` / `rendered_segments.json` 中 100% 保持原契约不变。
- **输出兼容**：原 ZIP 字节一字不改，仅追加 `<prefix>/manifest.json`、`<prefix>/manifest-validation.json`、`<prefix>/rendered_segments.json` 以及逐 Slide 的 `001-seg-001.mp3` + `001-seg-001.receipt.json`（含精确 `ffprobe` 时长与 SHA-256），可直接拖入现有 `FinanceVideoStudio.exe` 零改动导入，跳过 Fish API 请求。

## 5 条铁律（已在代码中强制执行）

1. **禁止 `enable_prefix_caching: true`**：`build_fused_deploy_yaml` 严格校验 `enable_prefix_caching: false`。
2. **彻底清理 GPU 子进程**：`kill_vllm_gpu_processes` 执行 `pkill -9 -f "/content/omni_env"` 并清理 `nvidia-smi --query-compute-apps=pid` 中所有非当前内核 PID，杜绝 `VLLM::EngineCore` 僵尸进程。
3. **连接池必须大于并发数**：`create_pooled_session(C)` 强制配置 `pool_connections=C+16, pool_maxsize=C+16`。
4. **音频质检 + 抢占退避重试**：每条 WAV 必须通过 HTTP 200 + `soundfile` 解码无 NaN + 合理时长 + `rms > 0.005` + `active(>0.01) > 10%`；遇 HTTP 500 `Request was preempted` 或质检失败最多指数退避重试 3 次，失败记录写入 `failed_segments.json` 支持断点续传。
5. **长度均衡调度防 KV 峰值**：`interleave_by_length` 按文本长度分桶交错投喂，逐 Slide 实时落盘 Drive 并更新 `checkpoint.json`。
