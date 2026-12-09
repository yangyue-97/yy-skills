# Phase 2–3：终态最小修复与跨机器安全部署

## 1. 源码修改原则（Phase 2）

1. **终态干净**：只保留唯一正确的参数形态与实现逻辑，不留兼容层、旧写法兜底、历史演进注释或调试探针。
2. **同步一致**：
   - 修改 Layer 2 `wps.js` 时，同步检查并更新同目录 `wps_agent/action_help.json`、`action_routes.json`、`agent_tools.json`，确保文档与实现 100% 对齐；
   - 修改 Layer 1 端内技能文档时，保持规则简洁可执行，明确给出正确路径与禁止模式。
3. **修改后先过静态检查**（JS 语法、JSON 解析、模块单测）。若本机已安装可选技能 `wps-jsapi-live`，可先对纯 JSAPI 改动做秒级接口烟测。

## 2. 跨机器全副本安全部署（Phase 3）

本机 WPS 存在**跟包目录 + 全架构下发插件池（`__attr.plg`）+ 端内沙箱技能目录（`.sandbox-skills-ok`）**三重落点。统一使用 `fixkit.py deploy`：

```powershell
# Layer 1：部署端内技能树到 wps.runtime_skills_dir + 全部存在的下发插件池 kcoworkdockskills_*/skills（自动解锁 __attr.plg）
python -X utf8 $FK deploy --layer 1 --stop-wps --backup-dir "<work_dir>/backup_l1"

# Layer 2：部署 kwpsapiex（含 wps_agent/）到跟包 + 全部存在的下发版本池
python -X utf8 $FK deploy --layer 2 --stop-wps --backup-dir "<work_dir>/backup_l2"

# Layer 3：部署编译好的插件产物到跟包 + 同名下发池
python -X utf8 $FK deploy --layer 3 --plugin "<插件名>" --artifact-dir "<编译产物目录>" --stop-wps --backup-dir "<work_dir>/backup_l3"
```

> **Layer 1 生效路径避坑**：当 `addon_pool_root` 中存在下发插件 `kcoworkdockskills_*` 时，WPS 端内实际优先加载 `<addon_pool_root>/<arch>/kcoworkdockskills_*/skills`（该目录同级含 `__attr.plg`、`.sandbox-skills-ok`、`download.7z`），仅替换 `runtime_skills_dir` 不会生效。`fixkit.py deploy --layer 1` 会自动扫描并同步两处落点；若源码仓库与打包后插件内的子目录结构有差异（如 `docx/skills/wps-jsapi/` 与顶层 `wps-jsapi/`），需确认修改落在插件实际加载的子目录后再跑 After。

### 内置安全保障
- **防误杀用户工作文档**：若检测到 WPS 进程在运行且未显式传入 `--stop-wps`，`deploy` 会直接列出进程并安全中止，绝不静默强杀；
- **自动解锁检测**：仅当下发池中实际存在对应 `<plugin>_*` 目录（Layer 1 为 `kcoworkdockskills_*`，Layer 2 为 `kwpsapiex_*`，Layer 3 为 `<plugin>_*`）且包含 `__attr.plg` 时，才调用配置项 `tools.attr_plg_unlocker` 执行解锁；未配置解锁器时直接中止并提示前置解锁，避免覆盖后被 WPS 静默还原；
- **兼容 WPS 12.9+ 与多架构池**：自动扫描 `wps.addon_pool_root` 下所有架构目录（`win-i386`、`win-x64` 等）；若新版 WPS 无对应池目录，记录 `pool_dirs=0 (installed-only)` 并正常只部署跟包目录；
- **禁止破坏性镜像**：始终增量覆盖，不删除目标端独有文件（如 `wordloom/index.js`、`License.txt`、`CMakeLists.txt` 自动排除）；
- **原子备份与一键回滚**：每次 `deploy` 生成 `<backup_dir>/deploy_manifest.json`；任何异常或需恢复本机环境时运行：

```powershell
python -X utf8 $FK rollback --manifest "<work_dir>/backup_l2/deploy_manifest.json" --stop-wps
```

## 3. 双次哈希核验（防运行期还原）

1. **部署后立即核验**：
   ```powershell
   python -X utf8 $FK check-deploy --layer 2 --out "<work_dir>/deploy_check.json"
   ```
   逐文件比对源码与全部生效落点的 SHA256 与字节数，0 差异方可进入 Phase 4。
2. **跑测后二次复核**：执行 Phase 4 `run-case --tag after --verify-layer 2` 时，会在 WPS 运行结束后再次核对关键文件 SHA256；若发现运行期间被 `.sandbox-skills-ok` 或 `download.7z` 还原，立刻标红并阻断 `verify-fix`。
