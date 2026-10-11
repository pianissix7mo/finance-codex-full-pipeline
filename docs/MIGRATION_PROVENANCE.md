# V2 来源与边界

V2 从用户已验证成功的 Windows MVP 提交 `689c435c7787211c12869c146809cc5ae56380e3` 演进；早期曾在临时开发分支开展工作。

2026-10-09 将继承 V2 的后续补丁、静态审查和必要修复整合到 `main`。旧开发分支已删除；`main` 是维护与生产分支，现有 Workflow 和打包白名单还允许 `feature/multichannel-science-themes-20261010` 预览分支。历史版本通过 Git 提交记录追溯。`youtube-short-publisher` 生产仓库未修改。未导入、提交或传输用户真实 API Key / OAuth Token。

保留成功生产的媒体与 direct YouTube 核心。旧模型与云端 orchestration 已替换为最终 Manifest 契约和本地队列；当前队列按顺序开始，在 Stage 8 持久化成功后流水线交接，最多三个控制器并行、上传单槽、Processing 后台只读核对。

2026-10-11 审计以 `015cb87f863d23c4a3cdb213d6bd5a9ccc432e6b` 为基线，修改保留在独立分支，不改变默认分支、不合并、不触发 EXE 构建。当前机制与验证边界统一见 [V2 架构审计及测试](V2_AUDIT_AND_TESTS.md)；历史审计仅作为当时状态记录。

