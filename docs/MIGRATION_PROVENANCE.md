# V2 来源与边界

V2 从用户已验证成功的 Windows MVP 提交 `689c435c7787211c12869c146809cc5ae56380e3` 演进；早期曾在临时开发分支开展工作。

2026-10-09 将继承 V2 的后续补丁、静态审查和必要修复整合到 `main`。旧开发分支已删除；现在只有 `main` 作为维护、生产和 Windows EXE 构建分支。历史版本通过 Git 提交记录追溯，不依赖已删除的分支。`youtube-short-publisher` 生产仓库未修改。未导入、提交或传输用户真实 API Key / OAuth Token。

保留成功生产的媒体与 direct YouTube 核心。旧模型与云端 orchestration 已替换为最终 Manifest 契约和本地顺序队列。

