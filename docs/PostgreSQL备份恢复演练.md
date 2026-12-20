# PostgreSQL 17 隔离备份与恢复演练

在 Windows 仓库根目录执行。需要 Docker Desktop 的 desktop-linux 上下文、Git for Windows、已安装测试依赖和 psycopg 的项目虚拟环境。确保部署脚本使用 LF 换行。命令只在本次 Python 进程开启演练。

```powershell
.\runtime\.venv\Scripts\python.exe -B -c "import os,pytest; os.environ['RUN_PG_DRILL']='1'; raise SystemExit(pytest.main(['-q','-s','backend/tests/test_pg_backup_drill.py']))"
```

测试为每次运行生成独立 Compose 项目、口令和临时根目录。数据库使用 postgres:17-bookworm、内存数据目录和本机随机端口。测试调用仓库中的 init-database.sh、backup.sh 和 restore.sh。应用账号执行迁移和业务数据检查。结束时移除测试项目和演练目录。

## 本地结果

- 首轮发现默认部署将应用目录挂载到 runtime/app，而旧脚本从 runtime/storage 归档，导致两个样例文件均未备份。按默认布局改为 runtime/app/storage，兼容平铺旧目录。非默认 RUNTIME_DIR 需单独核对实际挂载。
- 原恢复脚本在 DO 块中引用 psql 变量，出现 SQL 语法错误。改用 psql 条件命令按需创建角色。
- 修复后验证 40 张 public 表、共 10 行合成数据和两个文件。检查 dump 大小和 SHA-256，截断 dump 后确认恢复遭拒且两个观察容器仍在运行。
- 删除任务、修改空间名称、删除 CSV、破坏二进制文件。恢复后逐表比较行内容，按相对路径逐字节比较文件，用 FastAPI TestClient 验证 /readyz、登录和任务详情。
- 重新创建无应用角色的空 PostgreSQL 实例，使用相同备份再次恢复。普通应用账号可连接，全部表内容与原始快照一致。

## 验证边界

api 和 operations 使用占位容器观察停启。真实接口检查在宿主机进程内完成。未验证完整服务重启、并发写入一致性、生产规模耗时或定时任务。脚本自身校验 dump 摘要、表行数及存储文件数，逐行和逐字节对比由演练额外执行。
