-- PostgreSQL 容器首次初始化时执行:创建平台状态库。
-- 业务库 resumes 由 POSTGRES_DB 环境变量自动创建;平台库需要单独建,
-- 供 LangGraph Checkpointer/Store 与 agent_tasks 任务队列使用(见 docs/architecture.md §5)。
CREATE DATABASE compony_agents;
