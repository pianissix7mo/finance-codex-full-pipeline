# V2 来源与边界

V2 从用户已验证成功的 Windows MVP 提交 689c435c7787211c12869c146809cc5ae56380e3 开始，开发分支为 feature/windows-local-oneclick-v2。

2026-10-09 分支统一：纳入完整继承 V2 的 local-test 分支八个后续补丁，再进行静态审查和必要修复，以正常快进方式整合至 main。原 V1、remotion-long-only 和 local-test 分支保留回退；youtube-short-publisher 生产仓库未修改。未导入、提交或传输用户真实 API Key / OAuth Token。

保留成功生产的媒体与 direct YouTube 核心。旧模型与云端 orchestration 已替换为最终 Manifest 契约和本地顺序队列。历史版本仍可从 V1 分支查看。

