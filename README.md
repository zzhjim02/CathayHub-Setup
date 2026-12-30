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
| `tools/patch_suite_legacy.py` | 修补全家桶 `suite` 模块：旧目录纠正、升级前清理旧程序文件、Finder 索引保护；安装前把 `C.APPS[].version` 同步成数据包真实版本（防 InstallWorker 把 version.json/DisplayVersion 写回旧 catalog 值） |
| `tools/patch_suite_version.py` | 修正全家桶内 `hub_wizard` 写死的旧版本号（`APP_VERSION` 与 `version.json` 模板） |
| `tools/patch_suite_home.py` | 默认勾选判定 `_detect_same`（按版本号比较 + Finder 公开版特例）；`home_exe` 本地已装 HOME 优先；`_is_user`/`_ignored`/`_same_pkgs` 修补；欢迎页更新提示；完成页无法打开 HOME 时禁用选项 |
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

3. **把数据包放到 `Cathay 全家桶安装程序.exe` 所在的那个目录**（与安装程序同目录；目录位置不固定、不写死，按实际环境决定）。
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
   **顺序必须 ①→②→③→④（每步以上一步产物为输入）**；`patch_suite_legacy.py`、`patch_suite_home.py` 幂等可重复跑，
   `patch_suite_embed.py`/`patch_suite_version.py` 若重跑请以未打过该步的 exe 为输入。
   注意：`patch_suite_version.py` 是临时纠正旧写死版本号用的——以后若全家桶换成新版本，应按 `version.json` 实际值替换，
   不要照抄旧版例子里的 `0.5.32`。

## 硬规则：绝不写死版本号（2026-12-29 定）

**版本号禁止硬编码在任何代码/模板里。** 唯一来源是 `version.json`（或由它注入的单一常量），
界面文案、注册表 `DisplayVersion`、安装后写入目录的 `version.json`、数据包版本必须全部从它读取。

- 反例（全家桶原装 `hub_wizard` 的教训）：模块顶层 `APP_VERSION='0.5.26'` 与 `_post` 的 PowerShell
  模板里 `{"version": "0.5.26"}` 写死 → 装完注册表/界面/`version.json` 全是 0.5.26。
- 每次发版后：在 exe 的 PYZ 模块与所有脚本里全局搜索旧版本字符串，确认残留为 0；
  `tools/patch_suite_version.py` 及 `tools/simulate_upgrade.py` 的版本检查都应覆盖这一点。
- 给新版软件打包时，`build_package.py` 的版本取源目录 `version.json`，不接受手填常量。

## 从零恢复（本地 CathaySetup 目录被清空 / 换机器时）

所有打包源码、补丁脚本、经验都在本仓库里，不需要依赖本地某个目录：

1. 克隆仓库（走 Clash socks5 代理）：

   ```bash
   git -c http.proxy=socks5h://127.0.0.1:7890 clone https://github.com/zzhjim02/CathayHub-Setup
   ```

2. 解释器：`C:\Users\zzhjim\AppData\Local\Python\pythoncore-3.14-64\python.exe`（Python 3.14，已装 PyQt6 / PyInstaller / pefile）。
3. 原料：
   - 软件交付目录（绿色版）：按实际环境用 `build_package.py --src "<交付目录>"` 传入（路径不写死）
   - 数据包/安装程序输出目录：由 `build_package.py --out` / `build_installer.py --pkg` 指定（不写死盘符/目录）；把产物放到 `Cathay 全家桶安装程序.exe` 所在目录即可
   - `assets/7za.exe`、`assets/hub_icon.ico` 已随仓库提供。
4. 流程就是上面 SOP 的 1→5 步：`build_package.py` → 把数据包放到全家桶安装程序所在目录 →（需要时）`build_installer.py` →
   对全家桶按顺序跑 `patch_suite_embed.py` → `patch_suite_legacy.py` → `patch_suite_version.py` → `patch_suite_home.py` →
   `--selftest` → `python tools/simulate_upgrade.py --exe <打完补丁的全家桶.exe>` → 用新文件替换交付目录里的旧文件 → 本仓库 `git push`。
5. 必须遵守的硬规则（详见「关键结论」）：
   - 不写死版本号：唯一来源 `version.json` / 数据包里的版本说明文件。
   - 无痛更新：保留用户数据（索引库/设置/别名表/`runtime\incoming\`/`local_files.db` 一律不覆盖）、删旧程序文件、
     旧带版本号目录改名纠正、`version.json` 强制覆盖。
   - 控制面板/注册表里软件名不带版本号；**没覆盖安装的组件不要动它的注册表**。
   - 自建的 7za 子进程一律 `CREATE_NO_WINDOW`。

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
- **版本号判定（2026-12-30 定稿）**：
  - **已装版本**：照 CathayHome 的做法读软件目录里的版本说明文件，`version.json` **最高优先级**；其次
    `校验值.txt`/`校验值.md`/`SHA256SUMS.txt`/`sha256.txt`（首行版本号，有 SHA256 需与入口 exe 对账）→ exe 文件名里的版本号 →
    `使用说明.txt`(Finder/PDG) / `README.md` 首行(OCR) / `CathayShelf/.version`(shelf) / `版本.txt`(Dir) →
    目录名里的版本号 → `Cathay PLUS 卸载/installed_versions.json` → 最后才是注册表 DisplayVersion。
    对应实现在 `patch_suite_legacy.py` 的 `_file_ver()` 与 `_VER_CFG`。
  - **本次（数据包）版本**：对使用版本说明文件的 PLUS 组件（shelf/pdg/ocr/dir），用数据包内同名文件的 CRC 与已装文件比对
    （`7za l -slt`，缓存 `_LAST_PLUS_CRC`；`suite.scan_packages` 打补丁缓存 `_LAST_PKGS` 供 Plan 取 PLUS 包路径）：
    CRC 相同 → 本次 = 已装；不同才 `7za e -so` 读包内容按正则解析（固实包 5-8 秒，只在确实更新时发生）；
    都没有才回退 `catalog.APPS[].version`（shelf 只看 `CathayShelf/.version`，不要把 catalog 的 1.2.3 当它的版本）。
  - **默认勾选**：只比版本号——`suite.Plan` 把 `_old_ver`/`_new_ver` 写进 `S.COMPONENTS`，`suite_wizard._detect_same()`
    被替换为纯版本号比较：相同 → 进 `same` → 默认不勾选；不同 → 默认勾选。
    （替换 `_detect_same`/`_same_pkgs` 这类嵌套 code object 时，**co_freevars 必须与原函数完全一致**
    `_detect_same`: `('_exp_ver','_installed_ver','_pkg_specs','_same_pkgs','self')`——新函数里引用一下占位即可。）
  - **Finder 公开版特例**：公开版与标准版的唯一区别 = 安装目录里有没有「标准版扩展数据包」独有的文件。本次 `pkgs['extra']` 存在时，
    用 `E.list_archive_details(extra包)` 动态取清单（size>0 且非 version.json），本地缺任一文件 → finder 不加入 `same`（默认勾选补库），
    即使版本号相同。**不要硬编码扩展文件名**（曾是 `aliyun.db`/`baidu_pan.db`，已按要求改成动态）。
- **控制面板程序名不能带版本号（2026-12-30）**：
  - `wizard._make_uninstaller` 写 `DisplayName = a['name'] + ' ' + a['title']`（无版本）。
    控制面板里旧值 `CathayDir ... v0.1.1` 是 2026-12-21 旧版安装器写的历史值（InstallDate=20261221），
    只有当该组件被真正覆盖安装时才会被安装器改写为无版本名——**没勾选、没安装的组件不要去重写它的注册表**。
    教训：曾加过"安装开头无条件校正所有 CathayPLUS.* DisplayName"，被用户明确否决并撤回（"没覆盖安装就别动"）。
  - 界面标题的「（已装 v…，无更新）/（已装 v… → 本次 v…）」只写进 `suite.COMPONENTS` 副本的 `title`（`plus_component` 是新建 dict，
    不会污染 `catalog.APPS`），不要把它带进注册表/卸载项/快捷方式名。
- **安装器写 version.json / DisplayVersion 用内置 catalog 的 version（会写回旧版）**：`wizard.InstallWorker._run_powershell` 从生成脚本的
  `-Name 'DisplayVersion' -Value '…'` 行解析出 `ver` 再写 `<安装目录>\version.json`；`ver` 来自 `C.APPS[].version`（catalog 写死）。
  修法（2026-12-30，覆盖全部 8 个 PLUS 组件）：`_run_plus` 安装前把 `C.APPS[].version` 同步为数据包真实版本 ——
  shelf/pdg/ocr/dir/home 读包内版本说明文件（可 `7za e -so`），extract/restore/repair 从包内顶层主程序 exe 文件名解析（`7za l -slt`）；
  `Plan._pkg_new_ver` 同步支持 extract/restore/repair，避免以后升级被误判「无更新」。 2026-12-30 晚：PLUS 数据包 7 个组件都补了组件级 `version.json`，`_pkg_new_ver` 改为 **version.json 最高优先**（与已装判定一致）。dir/home 目前无版本文件仍用 catalog（0.1.1 / 1.0.0，与包一致），
  以后升级时在数据包放 `dir\版本.txt` / `home\version.json` 即可自动跟随。
- **子进程黑框**：任何自建的 `subprocess` 调 `7za` 等（如 `_pkg_crc_map`/`_pkg_read_text`）必须带
  `creationflags=0x08000000`（CREATE_NO_WINDOW），否则 GUI 向导打开会闪黑框。原装 `wizard._load_pkg` 已有此写法。
- **BUG 记录**：
  - `_is_user` 曾被早期补丁用 `.strip('/')` 把 `_UF['shelf']=('CathayShelf\config\',)` 的尾斜杠剥掉 → shelf 用户配置被当成多余程序文件
    → `_same_pkgs` 判 False → shelf 永远默认勾选。已修为保留尾斜杠判断（`raw.endswith('/')` → 前缀匹配）。
  - `_same_pkgs` 对 0 字节文件（7za 不给 CRC → 空串）会 `return False`，已改为 `size==0` 跳过（现在默认勾选已不依赖它，但保留修复）。
  - 嵌套函数里用 `re` 必须用 `__init__` 顶部 `import re` 那个闭包名；`_file_ver` 里的 `_re` 是它的局部，外层看不到（会被 except 吞成 fallback）。
  - `.cathay_owner` 标记文件（`CathayShelf/_internal/.cathay_owner`）、home 运行数据 `_internal/data/` 必须在 `_ignored`/`_is_user` 里忽略。
  - 乱改用户注册表/用户数据是红线：自检/测试不要碰真实安装目录与真实注册表（只用 fake winreg 与临时目录）。
- **HOME 相关**：`home_exe` 优先取本地已装位置（注册表 `CathayPLUS.home`），本地已有/缺 PLUS 包时完成页直接调本地 CathayHome；本地也没有时完成页选项置灰禁用；
  欢迎页注明：版本不同才覆盖升级、版本相同默认沿用本地。
- **图标**：从旧 exe 用 pefile 提 RT_ICON/RT_GROUP_ICON 拼 .ico；`--icon` 打包。
  资源一致但资源管理器还显示旧图标 → 图标缓存问题（`ie4uinit -show` 或重启 explorer.exe）。
- **代理（Clash）**：git push 用
  `git -c http.proxy=socks5h://127.0.0.1:7890 push`；
  环境变量里的 `http://127.0.0.1:6362`/`http://127.0.0.1:7890` 作 HTTP 代理会 502 / TLS 握手失败。
