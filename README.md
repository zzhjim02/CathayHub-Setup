# CathayHub / Cathay 系列：数据包与安装程序工具

给 Cathay 系列软件（CathayHub、CathayPLUS、CathayFinder、CathayOCR Pro 等）制作
「程序数据包 `.cathaydata`」「单文件一键安装 exe」，以及修补「Cathay 全家桶安装程序.exe」
的工具与经验记录。详细技术笔记见 `docs/打数据包与安装程序修补经验.md`。

## 目录

| 路径 | 说明 |
|---|---|
| `tools/build_package.py` | 从软件交付目录生成 `.cathaydata` 数据包（7z，排除个人数据） |
| `tools/build_installer.py` | 生成单文件一键安装 exe：PyQt6 向导 + 内嵌数据包（`--icon` 用 `assets/hub_icon.ico`） |
| `tools/patch_suite_embed.py` | 修补全家桶 `embed.plan_install`：全局放行所有 `version.json` |
| `tools/patch_suite_legacy.py` | 修补全家桶 `suite` 模块：旧目录纠正、升级前清理旧程序文件、Finder 索引保护 |
| `tools/patch_suite_version.py` | 修正全家桶内 `hub_wizard` 写死的旧版本号（`APP_VERSION` 与 `version.json` 模板） |
| `tools/patch_suite_home.py` | `home_exe` 本地已装 HOME 优先；`_is_user` 识别 home 运行数据；欢迎页更新提示；完成页无法打开 HOME 时禁用选项 |
| `tools/extract_icon.py` | 从旧版 exe 提取原始多尺寸图标（PE 资源 RT_ICON / RT_GROUP_ICON → .ico） |
| `tools/simulate_upgrade.py` | 无头模拟「旧版已安装」状态，验证升级逻辑（假注册表 + 假目录） |
| `installer/`、`hub_wizard.py` | 一键安装 exe 的安装核心（检测旧版、清理旧程序文件、保留个人数据、覆盖、回滚） |
| `assets/7za.exe` | 7-Zip 独立解压器（来自原安装程序） |
| `assets/hub_icon.ico` | 从 `0.5.26 一键安装.exe` 提取的图标（16/24/32/48/64/128/256 七个尺寸） |
| `_test/run_tests.py` | 全新安装 / 覆盖升级 / 回滚 / 换目录迁移 的隔离测试 |
| `docs/打数据包与安装程序修补经验.md` | 完整经验笔记（格式、修补点、踩坑、验证方法） |

## 下次给新版软件打数据包（SOP）

1. **生成数据包**

   ```bash
   python tools/build_package.py --src "<软件交付目录>" --out "dist\CathayHub <版本> 程序数据包.cathaydata"
   ```

   会排除个人数据（索引库、`cathayviewer_settings.json`、`cathaysearch.ini`、路径映射等），
   排除后用 7z 打包。数据包是**平铺结构**（无顶层目录），与 0.5.26 一致。

2. **验证全家桶能识别**（原装 `embed` 逻辑：`classify_archive` → `hub`；
   `plan_install(pkg,'hub')` 的 `allowed` 应含 `version.json`、`unknown` 为 0）

3. **放入 `Z:\个人资料本地备份库`**，与 `Cathay 全家桶安装程序.exe` 同目录。
   文件名可以改，`.cathaydata` 扩展名必须保留（全家桶按归档内容特征识别，不看文件名）。

4. **需要单文件一键安装 exe 时**

   ```bash
   python tools/build_installer.py --pkg "dist\CathayHub <版本> 程序数据包.cathaydata"
   ```

   产物：`CathayHub 面向人文社科研究的全文检索与阅读工具 <版本> 一键安装.exe`
   （安装程序与数据包合一，无配套数据包；图标取 `assets/hub_icon.ico`）。

5. **给「Cathay 全家桶安装程序.exe」打补丁**（如果换成了新的全家桶 exe）

   ```bash
   # ① 放行全部 version.json（同时修掉各软件 version.json 不更新的问题）
   python tools/patch_suite_embed.py <全家桶.exe> <新全家桶.exe>
   # ② 旧版带版本号目录纠正 + 升级前清理旧程序文件（保留用户文件） + Finder 索引保护
   python tools/patch_suite_legacy.py <上一步产物> <新全家桶.exe>
   # ③ 修正写死的旧版本号（hub_wizard 的 APP_VERSION / version.json 模板）
   python tools/patch_suite_version.py <上一步产物> <新全家桶.exe> --module hub_wizard --old 0.5.26 --new 0.5.32
   # ④ HOME 相关：本地已装且同版本则不重装、完成页调用本地 CathayHome；无 HOME 时选项禁用
   python tools/patch_suite_home.py <上一步产物> <新全家桶.exe>
   ```

   打完后 `新全家桶.exe --selftest` 应返回 `"ok": true`，并用 `tools/simulate_upgrade.py` 复验。

## 硬规则：绝不写死版本号（2026-12-29 定）

**版本号禁止硬编码在任何代码/模板里。** 唯一来源是 `version.json`（或由它注入的单一常量），
界面文案、注册表 `DisplayVersion`、安装后写入目录的 `version.json`、数据包版本必须全部从它读取。

- 反例（全家桶原装 `hub_wizard` 的教训）：模块顶层 `APP_VERSION='0.5.26'` 与 `_post` 的 PowerShell
  模板里 `{"version": "0.5.26"}` 写死 → 装完注册表/界面/`version.json` 全是 0.5.26。
- 每次发版后：在 exe 的 PYZ 模块与所有脚本里全局搜索旧版本字符串，确认残留为 0；
  `tools/patch_suite_version.py` 及 `tools/simulate_upgrade.py` 的版本检查都应覆盖这一点。
- 给新版软件打包时，`build_package.py` 的版本取源目录 `version.json`，不接受手填常量。

## 关键结论（速查）

- **全家桶识别**：只看 `.cathaydata` 归档清单的内容特征，文件名任意；扩展名必须 `.cathaydata`。
- **version.json 必须放行**：原装 `plan_install` 各分支都跳过顶层 `version.json`（0.5.26 时代就如此），
  `patch_suite_embed.py` 在返回前全局补进所有 `version.json` 并移出 unknown。
- **覆盖**：`embed.extract_7z` 的 7za 命令带 `-y`，放行的同名文件会被直接覆盖（实测通过）。
- **旧版 PLUS 目录名**：旧版把 OCR 装在 `CathayOCR v1.3.5 Lite 轻量版`（带版本号）；
  新版规范目录 `CathayOCR Lite 轻量版`。`suite.Plan` 会解除锁定、`_run_plus` 会把旧目录改名到规范名。
- **升级前清理**：`suite.install` 对已安装目录按新包清单比对：删旧程序文件；保留用户文件
  （配置/数据扩展名 + Hub 专属白名单 + `runtime\incoming\`）。
- **Finder**：`local_files.db`（本地文件库索引）**一律不覆盖**；`aliyun.db`、`baidu_pan.db`
  与公共书目库正常覆盖。
- **版本号写死**：全家桶 exe 里的 `hub_wizard` 模块把 `APP_VERSION='0.5.26'` 写死，且 `_post` 的
  PowerShell 模板里 `version.json` 内容也写死 `0.5.26` → 装完注册表 `DisplayVersion` / 界面仍显示 0.5.26。
  用 `patch_suite_version.py` 替换为 `0.5.32`。数据包/绿色版里的程序文件本身是一致的。
- **HOME 与升级提示**：`home` 的同版本检测忽略其运行数据 `_internal/data/`，并忽略 `_internal/.cathay_owner` 标记（否则跑了 CathayHome / shelf 永远被判有变化、默认勾选重装）；`home_exe` 优先取本地已装位置（注册表 `CathayPLUS.home`），本地已有/缺 PLUS 包时完成页直接调本地 CathayHome；本地也没有时完成页选项置灰禁用。欢迎页注明：版本不同才覆盖升级、版本相同默认沿用本地；各组件标题显示 `（已装 vX，无更新）` 或 `（已装 vX → 本次 vY）`。**已装版本的判定照 CathayHome：读软件目录下的版本说明文件（`version.json` 最高优先级 → `校验值.txt` → exe 文件名 → `使用说明.txt`/`README.md`/`CathayShelf/.version`/`版本.txt` → 目录名 → `installed_versions.json` → 最后才注册表）。本次（数据包）版本同样读数据包的版本说明文件（特别是 CathayShelf 只看 `CathayShelf/.version`；用包内文件 CRC 与已装比对判断是否同版本）。**
- **图标**：从旧 exe 用 pefile 提 RT_ICON/RT_GROUP_ICON 拼 .ico；`--icon` 打包。
  资源一致但资源管理器还显示旧图标 → 图标缓存问题（`ie4uinit -show` 或重启 explorer.exe）。
- **代理（Clash）**：git push 用
  `git -c http.proxy=socks5h://127.0.0.1:7890 push`；
  环境变量里的 `http://127.0.0.1:6362`/`http://127.0.0.1:7890` 作 HTTP 代理会 502 / TLS 握手失败。
