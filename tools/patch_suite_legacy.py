# -*- coding: utf-8 -*-
"""修补全家桶安装程序内嵌 suite 模块：升级安装时纠正旧版写死版本号的路径。

旧版（如 CathayPLUS 1.0.0）把 OCR 目录命名成「CathayOCR v1.3.5 Lite 轻量版」，
带版本号；新版规范目录是「CathayOCR Lite 轻量版」。
原 suite.Plan 只做“解除锁定、装到规范名目录”，旧带版本号目录会原样残留。

本补丁：
  1. Plan.__init__：记录被解除锁定的旧目录到 self.legacy[cid]（新增属性，其余逻辑不变）。
  2. _run_plus：在真正开始安装 PLUS 小工具前，把仍存在的旧版带版本号目录
     重命名为现行规范目录（若规范目录不存在），保留旧目录中的用户数据；
     规范目录已存在时仅提示旧目录残留，不自动删除（避免误删用户数据）。

只替换 PYZ 内 suite 模块中两个函数的 code object，其余字节不变。
"""
from __future__ import annotations

import marshal
import os
import struct
import sys
import types
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import patch_suite_embed as P  # noqa: E402

NEW_INIT_SRC = r'''
def __init__(self):
    import re
    self.checked = {c['id']: bool(c.get('default')) for c in COMPONENTS}
    self.locked = existing_dirs()
    self.detected_root = installed_root()
    base = self.detected_root or ROOT_DEFAULT
    self.root_dir = base
    self.parents = {}
    self.legacy = {}
    for c in COMPONENTS:
        cid = c['id']
        loc = self.locked.get(cid)
        parent = base
        if loc:
            parent = os.path.dirname(loc.rstrip('\\/')) or loc
            leaf = os.path.basename(loc.rstrip('\\/'))
            if leaf != component_dir_name(cid) and re.search(r'v?\d+(\.\d+)+', leaf):
                self.locked.pop(cid, None)
                self.legacy[cid] = loc
        self.parents[cid] = parent
    self.opt_desktop = True
    self.opt_startmenu = True
    self.opt_launch_home = False
    # 已装版本判定：完全照 CathayHome 的做法，读软件目录里的版本说明文件（不先信注册表）
    _VER_CFG = {
        'finder': (r'^CathayFinder.*?(\d+\.\d+\.\d+)', ['使用说明.txt'], r'v?(\d+\.\d+\.\d+)'),
        'pdg': (r'^CathayPDG.*?(\d+\.\d+\.\d+)', ['使用说明.txt'], r'v(\d+\.\d+\.\d+)'),
        'ocr': (None, ['README.md'], r'^# .*v(\d+\.\d+\.\d+)'),
        'ocr_pro': (None, ['README.md'], r'^# .*v(\d+\.\d+\.\d+)'),
        'shelf': (r'^CathayShelf.*?(\d+\.\d+\.\d+)', ['发行说明_v0.5.2.md', 'CathayShelf/.version'], r'v?(\d+\.\d+\.\d+)'),
        'hub': (None, ['README.md'], r'v(\d+\.\d+\.\d+)'),
        'repair': (r'(\d+\.\d+\.\d+)', [], None),
        'restore': (r'(\d+\.\d+\.\d+)', [], None),
        'extract': (r'(\d+\.\d+\.\d+)', [], None),
        'dir': (r'(\d+\.\d+\.\d+)', ['版本.txt'], r'v?(\d+\.\d+\.\d+)'),
        'home': (None, ['version.json'], r'v?(\d+\.\d+\.\d+)'),
    }

    def _file_ver(_cid, _loc):
        import json
        import re as _re
        _d = _loc.rstrip('\\/')
        # 1) version.json 最高优先级（各软件目录下的规范版本说明文件）
        for _vn in ('version.json', 'Version.json'):
            _vp = os.path.join(_d, _vn)
            if os.path.isfile(_vp):
                try:
                    with open(_vp, 'r', encoding='utf-8-sig') as _f:
                        _vt = _f.read()
                    try:
                        _vd = json.loads(_vt)
                        _vv = str(_vd.get('version') or _vd.get('Version') or _vd.get('app_version') or '').strip()
                    except Exception:
                        _m = _re.search(r'v?(\d+\.\d+\.\d+)', _vt or '')
                        _vv = _m.group(1) if _m else ''
                    if _vv:
                        return _vv
                except OSError:
                    pass
        # 2) 《校验值.txt》等：首行版本号；给了 SHA256 就与入口 exe 对账，不符作废
        for _cn in ('校验值.txt', '校验值.md', 'SHA256SUMS.txt', 'sha256.txt'):
            _cp = os.path.join(_d, _cn)
            if not os.path.isfile(_cp):
                continue
            try:
                with open(_cp, 'r', encoding='utf-8', errors='ignore') as _f:
                    _ct = _f.read()
                _lines = _ct.strip().splitlines()
                _cm = _re.search(r'v?(\d+\.\d+\.\d+)', _lines[0]) if _lines else None
                if not _cm:
                    continue
                _cv = _cm.group(1)
                _hs = _re.findall(r'[Ss][Hh][Aa]256[:\s]+([0-9a-fA-F]{64})', _ct)
                if _hs:
                    import hashlib
                    _exe = None
                    for _en in (('CathayFinder 综合性图书检索引擎.exe',) if _cid == 'finder' else ()):
                        _p = os.path.join(_d, _en)
                        if os.path.isfile(_p):
                            _exe = _p
                            break
                    if not _exe:
                        try:
                            for _fn in sorted(os.listdir(_d)):
                                if _fn.lower().endswith('.exe'):
                                    _exe = os.path.join(_d, _fn)
                                    break
                        except OSError:
                            _exe = None
                    if not _exe:
                        continue
                    try:
                        _h = hashlib.sha256()
                        with open(_exe, 'rb') as _f:
                            for _chunk in iter(lambda: _f.read(1 << 20), b''):
                                _h.update(_chunk)
                        if _h.hexdigest().lower() not in [x.lower() for x in _hs]:
                            continue
                    except OSError:
                        continue
                return _cv
            except OSError:
                pass
        # 3) 照 CathayHome：exe 文件名里的版本号 → 版本说明文件内容 → 目录名里的版本号
        _cfg = _VER_CFG.get(_cid)
        if _cfg:
            _pat, _vfiles, _fpat = _cfg
            if _pat:
                try:
                    for _fn in sorted(os.listdir(_d)):
                        if _fn.lower().endswith('.exe'):
                            _m = _re.search(_pat, _fn)
                            if _m:
                                return _m.group(1)
                except OSError:
                    pass
            for _vn in (_vfiles or []):
                _vp = os.path.join(_d, _vn.replace('/', os.sep))
                if not os.path.isfile(_vp):
                    continue
                try:
                    with open(_vp, 'r', encoding='utf-8', errors='ignore') as _f:
                        for _ln in _f.read().splitlines()[:8]:
                            _m = _re.search(_fpat or r'v?(\d+\.\d+\.\d+)', _ln)
                            if _m:
                                return _m.group(1)
                except OSError:
                    pass
        _m = _re.search(r'v?(\d+\.\d+\.\d+)', os.path.basename(_d))
        if _m:
            return _m.group(1)
        return ''

    # 数据包内每个软件的版本说明文件（照 CathayHome；shelf 的版本号看 CathayShelf/.version）
    _PKG_VER_FILE = {
        'shelf': 'CathayShelf/.version',
        'pdg': '使用说明.txt',
        'ocr': 'README.md',
        'dir': '版本.txt',
        'home': 'version.json',
    }
    _PKG_SRC_DIR = {'ocr': 'ocr_lite'}

    def _crc32_file(_p):
        import zlib
        try:
            _h = 0
            with open(_p, 'rb') as _f:
                for _cc in iter(lambda: _f.read(1 << 20), b''):
                    _h = zlib.crc32(_cc, _h)
            return '%08X' % (_h & 0xFFFFFFFF)
        except OSError:
            return ''

    def _pkg_crc_map(_pkg):
        import subprocess
        _g = globals()
        _c = _g.get('_LAST_PLUS_CRC')
        if isinstance(_c, dict):
            return _c
        _m = {}
        try:
            _sz = E.sevenz_exe() if hasattr(E, 'sevenz_exe') else ''
            if _sz and os.path.isfile(_sz):
                _pr = subprocess.run([_sz, 'l', '-slt', '-sccUTF-8', _pkg], capture_output=True, creationflags=0x08000000)
                _txt = _pr.stdout.decode('utf-8', 'replace')
                _cur = None
                for _ln in _txt.splitlines():
                    if _ln.startswith('Path = '):
                        _cur = _ln[7:].strip().replace('/', '\\').lower()
                    elif _ln.startswith('CRC = ') and _cur:
                        _m[_cur] = _ln[6:].strip().upper()
        except Exception:
            pass
        _g['_LAST_PLUS_CRC'] = _m
        return _m

    def _pkg_read_text(_pkg, _rel):
        import subprocess
        try:
            _sz = E.sevenz_exe() if hasattr(E, 'sevenz_exe') else ''
            if _sz and os.path.isfile(_sz):
                _pr = subprocess.run([_sz, 'e', '-so', '-sccUTF-8', _pkg, _rel], capture_output=True, creationflags=0x08000000)
                if _pr.returncode == 0:
                    return _pr.stdout.decode('utf-8', 'ignore')
        except Exception:
            pass
        return ''

    def _pkg_new_ver(_cid, _old, _loc):
        # 本次（数据包内）版本：对用版本说明文件的软件，比对包内文件与已装文件 CRC；
        # 一致说明数据包未改该文件 → 本次版本 == 已装版本；不一致才解包读内容。
        try:
            _pk = globals().get('_LAST_PKGS') or {}
            _pp = _pk.get('plus') or ''
            if not _pp or not os.path.isfile(_pp):
                return ''
            # 组件级 version.json 最高优先（与「已装版本」判定一致）：
            # 已装目录里的 version.json 与包内 CRC 相同 → 本次 = 已装（快）；否则读包内 version.json 的 version。
            _src0 = _PKG_SRC_DIR.get(_cid, _cid)
            try:
                _vp_inst = os.path.join(_loc.rstrip('\\/'), 'version.json') if _loc else ''
                _cm0 = _pkg_crc_map(_pp)
                if _old and _vp_inst and os.path.isfile(_vp_inst) and _cm0 and _cm0.get((_src0 + '\\version.json').lower()) == _crc32_file(_vp_inst):
                    return _old
                _vjt = _pkg_read_text(_pp, (_src0 + '/version.json'))
                if _vjt:
                    import re as _re0
                    _mv = _re0.search(r'"version"\s*:\s*"v?(\d+\.\d+\.\d+)"', _vjt)
                    if _mv:
                        return _mv.group(1)
            except Exception:
                pass
            if _cid in ('extract', 'restore', 'repair'):
                # 这三个没有版本说明文件：从数据包里该组件顶层主程序 exe 文件名解析版本
                _g = globals()
                _pl = _g.get('_LAST_PLUS_PATHS')
                if not isinstance(_pl, list):
                    import subprocess as _sp3
                    _pl = []
                    try:
                        _sz3 = E.sevenz_exe() if hasattr(E, 'sevenz_exe') else ''
                        if _sz3 and os.path.isfile(_sz3):
                            _pr3 = _sp3.run([_sz3, 'l', '-slt', '-sccUTF-8', _pp], capture_output=True, creationflags=0x08000000)
                            _lt3 = _pr3.stdout.decode('utf-8', 'replace')
                            _pl = [ln[7:].strip() for ln in _lt3.splitlines() if ln.startswith('Path = ')]
                    except Exception:
                        _pl = []
                    _g['_LAST_PLUS_PATHS'] = _pl
                import re as _re3
                _rx3 = _re3.compile(r'^' + _re3.escape(_cid) + r'\\[^\\]+?(\d+\.\d+\.\d+)[^\\]*\.exe$', _re3.I)
                for _pth3 in _pl:
                    _m3 = _rx3.match(_pth3)
                    if _m3:
                        return _m3.group(1)
                return ''
            _rel = _PKG_VER_FILE.get(_cid)
            if not _rel:
                return ''
            _src = _PKG_SRC_DIR.get(_cid, _cid)
            if _old and _loc:
                _inst = os.path.join(_loc, _rel.replace('/', os.sep))
                if os.path.isfile(_inst):
                    _key = (_src + '\\' + _rel.replace('/', '\\')).lower()
                    _cm = _pkg_crc_map(_pp)
                    if _cm and _cm.get(_key) == _crc32_file(_inst):
                        return _old
            _txt = _pkg_read_text(_pp, (_src + '/' + _rel))
            if _txt:
                _cfg = _VER_CFG.get(_cid) or (None, None, None)
                _fpat = _cfg[2] or r'v?(\d+\.\d+\.\d+)'
                for _ln in _txt.splitlines()[:8]:
                    _m = re.search(_fpat, _ln)
                    if _m:
                        return _m.group(1)
        except Exception:
            pass
        return ''

    try:
        import winreg
        _base = 'Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall'
        _keys = {'hub': 'CathayHub', 'finder': 'CathayFinder', 'ocr_pro': 'CathayOCRPro'}
        for c in COMPONENTS:
            _cid = c.get('id') or ''
            _loc = self.locked.get(_cid) or self.legacy.get(_cid)
            _orig = c.get('_title_orig')
            if _orig is None:
                _orig = c.get('title', '')
                c['_title_orig'] = _orig
            if not _loc:
                c['title'] = _orig
                continue
            _old = _file_ver(_cid, _loc)
            # 次选：PLUS 小工具的集中版本说明 installed_versions.json
            if not _old:
                try:
                    import json
                    _pdir = os.path.dirname(_loc.rstrip('\\/'))
                    for _dn in os.listdir(_pdir):
                        if '卸载' not in _dn:
                            continue
                        _ivf = os.path.join(_pdir, _dn, 'installed_versions.json')
                        if os.path.isfile(_ivf):
                            with open(_ivf, 'r', encoding='utf-8-sig') as _f:
                                _apps = (json.load(_f).get('apps') or {})
                            _it = _apps.get(_cid) or {}
                            _old = str(_it.get('version') or '').strip()
                            if _old:
                                break
                except Exception:
                    _old = ''
            # 兜底：注册表 DisplayVersion
            if not _old:
                try:
                    _key = _keys.get(_cid) or ('CathayPLUS.' + _cid)
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _base + '\\' + _key) as _k:
                        _old = str(winreg.QueryValueEx(_k, 'DisplayVersion')[0] or '').strip()
                except OSError:
                    _old = ''
            if _cid == 'hub':
                _new = str(getattr(HW, 'VERSION', '') or '')
            elif _cid == 'finder':
                _new = str(getattr(FW, 'VERSION', '') or '')
            elif _cid == 'ocr_pro':
                _new = str(PRO_VERSION or '')
            else:
                # 本次版本优先按数据包内的版本说明文件判定（shelf 看 CathayShelf/.version）
                _new = _pkg_new_ver(_cid, _old, _loc)
                if not _new:
                    _new = str(c.get('version') or '')
                if not _new:
                    try:
                        for _a in C.APPS:
                            if _a.get('id') == _cid:
                                _new = str(_a.get('version') or '')
                                break
                    except Exception:
                        _new = ''
            try:
                c['_old_ver'] = _old or ''
                c['_new_ver'] = _new or ''
            except Exception:
                pass
            if _old and _new:
                if _old.lstrip('vV') == _new.lstrip('vV'):
                    c['title'] = _orig + '（已装 v' + _old + '，无更新）'
                else:
                    c['title'] = _orig + '（已装 v' + _old + ' → 本次 v' + _new + '）'
            else:
                c['title'] = _orig
    except Exception:
        pass
'''

NEW_RUN_SRC = r'''
def _run_plus(plan, pkg, lo, hi, on_progress, on_log, cancel_cb):
    # 安装器（wizard.InstallWorker）写注册表 DisplayVersion 与安装目录 version.json 时用的是 C.APPS 里内置的
    # version（可能落后于数据包，如 PDG 写死 0.2.0）→ 安装前从数据包里读各组件的真实版本（版本说明文件），
    # 同步进 C.APPS 的 version，否则覆盖/全新安装后 version.json 会被写回旧版本号。
    try:
        import subprocess as _sp
        import re as _re2
        _pk = globals().get('_LAST_PKGS') or {}
        _pp = _pk.get('plus') or ''
        _sz = E.sevenz_exe() if hasattr(E, 'sevenz_exe') else ''
        _pkgver = {
            'shelf': ('shelf', 'CathayShelf/.version', r'v?(\d+\.\d+\.\d+)'),
            'pdg': ('pdg', '使用说明.txt', r'v(\d+\.\d+\.\d+)'),
            'ocr': ('ocr_lite', 'README.md', r'^# .*v(\d+\.\d+\.\d+)'),
            'dir': ('dir', '版本.txt', r'v?(\d+\.\d+\.\d+)'),
            'home': ('home', 'version.json', r'"version"\s*:\s*"v?(\d+\.\d+\.\d+)"'),
        }
        _nv_map = {}
        for _c in COMPONENTS:
            _cid = str(_c.get('id') or '')
            _nv = str(_c.get('_new_ver') or '').strip()
            if _cid and _nv:
                _nv_map[_cid] = _nv
        _sel_ids = set(plan.selected_plus_apps() or [])
        if _pp and os.path.isfile(_pp) and _sz and os.path.isfile(_sz) and _sel_ids:
            for _cid in _sel_ids:
                _spec = _pkgver.get(_cid)
                if not _spec:
                    continue
                _src, _rel, _fpat = _spec
                try:
                    _pr = _sp.run([_sz, 'e', '-so', '-sccUTF-8', _pp, (_src + '/' + _rel)],
                                  capture_output=True, creationflags=0x08000000)
                    if _pr.returncode == 0:
                        _txt = _pr.stdout.decode('utf-8', 'ignore')
                        for _ln in _txt.splitlines()[:8]:
                            _m = _re2.search(_fpat, _ln)
                            if _m:
                                _nv_map[_cid] = _m.group(1)
                                break
                except Exception:
                    pass
            # 没有版本说明文件的组件（extract/restore/repair）：从数据包里主程序 exe 文件名里解析版本
            try:
                _pr2 = _sp.run([_sz, 'l', '-slt', '-sccUTF-8', _pp], capture_output=True, creationflags=0x08000000)
                if _pr2.returncode == 0:
                    _lt2 = _pr2.stdout.decode('utf-8', 'replace')
                    _paths2 = [ln[7:].strip() for ln in _lt2.splitlines() if ln.startswith('Path = ')]
                    for _cid2 in ('extract', 'restore', 'repair'):
                        if _cid2 not in _sel_ids:
                            continue
                        _rx2 = _re2.compile(r'^' + _re2.escape(_cid2) + r'\\[^\\]+?(\d+\.\d+\.\d+)[^\\]*\.exe$', _re2.I)
                        for _pth2 in _paths2:
                            _m2 = _rx2.match(_pth2)
                            if _m2:
                                _nv_map[_cid2] = _m2.group(1)
                                break
            except Exception:
                pass
        for _a in (getattr(C, 'APPS', None) or []):
            _nv = _nv_map.get(str(_a.get('id') or ''))
            if _nv:
                _a['version'] = _nv
    except Exception:
        pass
    legacy = getattr(plan, 'legacy', None) or {}
    for cid, old in legacy.items():
        new = plan.target_dir(cid)
        try:
            if os.path.isdir(old) and not os.path.exists(new):
                os.makedirs(os.path.dirname(new.rstrip('\\/')), exist_ok=True)
                os.rename(old, new)
                on_log('已纠正旧版安装路径：' + os.path.basename(old.rstrip('\\/')) + ' → ' + os.path.basename(new.rstrip('\\/')))
            elif os.path.isdir(old) and os.path.exists(new):
                on_log('旧版目录残留：' + old + '（新版已装到 ' + new + '，确认无需保留后可删除）')
        except OSError as e:
            on_log('旧版目录改名失败（' + old + '）：' + str(e))
    sel = W.Selection()
    sel.checked = {aid: False for aid in sel.checked}
    for aid in plan.selected_plus_apps():
        sel.checked[aid] = True
    sel.mode = 'separate'
    sel.install_dir = plan.root_dir
    sel.per_app_dirs = {a['id']: plan.target_dir(a['id']) for a in C.APPS}
    sel.opt_desktop = plan.opt_desktop
    sel.opt_startmenu = plan.opt_startmenu
    sel.opt_uninstall = True
    sel.opt_launch_home = plan.opt_launch_home
    state = {'ok': False, 'err': '安装未完成'}

    def _done(ok, err):
        state['ok'], state['err'] = bool(ok), err or ''

    def _log(m):
        if m:
            on_log(m)

    w = W.InstallWorker(sel, archive_file=pkg)
    w.progress.connect(lambda p, msg: on_progress(lo + (hi - lo) * p / 100.0, msg))
    w.log.connect(_log)
    w.done.connect(_done)
    w.run()
    if not state['ok']:
        raise RuntimeError('PLUS 小工具安装失败：' + (state['err'] or '未知错误'))
'''


NEW_INSTALL_SRC = r'''
def install(plan, pkgs, on_progress, on_log, cancel_cb):
    import os
    units = plan.units()
    if not units:
        raise RuntimeError('没有选择任何要安装的软件')
    missing = missing_for(plan.checked, pkgs)
    if missing:
        raise RuntimeError('缺少数据包，无法安装：' + '、'.join(missing))

    def _clean_old(kind, plan, pkgs, on_log):
        import os
        try:
            import embed
            import catalog as _cat
        except Exception:
            return
        USER_EXT = ('.json', '.ini', '.cfg', '.conf', '.db', '.sqlite', '.sqlite3', '.csv',
                    '.txt', '.log', '.yaml', '.yml', '.toml', '.xml', '.md', '.qss',
                    '.pdf', '.epub', '.bak')
        HUB_KEEP = {
            'cathayviewer_settings.json', 'cathayviewer_index.db',
            'shared\\launcher.json', 'shared\\path_mapping.json',
            'config\\person_alias.csv', 'config\\publishers.csv',
            'config\\shelf_settings_readonly_ref.json',
            'runtime\\indexes.json', 'runtime\\hub_theme.qss',
            '_internal_search\\cathaysearch.ini',
            '_internal_search\\cathaysearch\\config\\person_alias.csv',
            '_internal_search\\cathaysearch\\config\\publishers.csv',
            '_internal_viewer\\config\\person_alias.csv',
            '_internal_viewer\\config\\publishers.csv',
            '_internal_viewer\\config\\shelf_settings_readonly_ref.json',
        }
        items = []
        if kind == 'plus' and _cat is not None:
            pkg = pkgs.get('plus')
            if not pkg:
                return
            try:
                fs = [f.replace('/', '\\').strip('\\') for f in embed.list_archive_files(pkg)]
            except Exception:
                return
            by = {}
            for f in fs:
                ps = f.split('\\')
                if len(ps) >= 2:
                    by.setdefault(ps[0].lower(), set()).add('\\'.join(ps[1:]).lower())
            legacy = getattr(plan, 'legacy', None) or {}
            for a in _cat.APPS:
                aid = a['id']
                d = plan.target_dir(aid)
                old = legacy.get(aid)
                if old and os.path.isdir(old) and not os.path.exists(d):
                    try:
                        os.makedirs(os.path.dirname(d.rstrip('\\/')), exist_ok=True)
                        os.rename(old, d)
                        on_log('已纠正旧版安装路径：' + os.path.basename(old.rstrip('\\/')) + ' → ' + os.path.basename(d.rstrip('\\/')))
                    except OSError:
                        pass
                newset = by.get(str(a.get('src_key') or aid).lower()) or set()
                if newset and os.path.isdir(d):
                    items.append((aid, d, newset))
        elif kind == 'hub':
            pkg = pkgs.get('hub')
            d = plan.target_dir('hub')
            if pkg and os.path.isdir(d):
                try:
                    fs = [f.replace('/', '\\').strip('\\') for f in embed.list_archive_files(pkg)]
                except Exception:
                    return
                if fs:
                    items.append(('hub', d, {f.lower() for f in fs}))
        elif kind == 'pro':
            pkg = pkgs.get('pro')
            d = plan.target_dir('ocr_pro')
            if pkg and os.path.isdir(d):
                try:
                    fs = [f.replace('/', '\\').strip('\\') for f in embed.list_archive_files(pkg)]
                except Exception:
                    return
                newset = set()
                for f in fs:
                    ps = f.split('\\')
                    if len(ps) >= 2:
                        newset.add('\\'.join(ps[1:]).lower())
                    else:
                        newset.add(f.lower())
                items.append(('ocr_pro', d, newset))
        elif kind == 'finder':
            d = plan.target_dir('finder')
            if os.path.isdir(d):
                newset = set()
                for key in ('main', 'extra'):
                    pkgp = pkgs.get(key)
                    if not pkgp:
                        continue
                    try:
                        fs = [f.replace('/', '\\').strip('\\') for f in embed.list_archive_files(pkgp)]
                    except Exception:
                        fs = []
                    for f in fs:
                        newset.add(f.lower())
                if newset:
                    items.append(('finder', d, newset))
        for aid, d, newset in items:
            removed = kept = 0
            for root, dirs, files in os.walk(d):
                for fn in files:
                    fp = os.path.join(root, fn)
                    rel = os.path.relpath(fp, d).replace('/', '\\').lower()
                    if rel in newset:
                        continue
                    ext = os.path.splitext(fn)[1].lower()
                    if aid == 'hub' and (rel in HUB_KEEP or rel.startswith('runtime\\incoming\\')):
                        kept += 1
                        continue
                    if ext in USER_EXT:
                        kept += 1
                        continue
                    try:
                        os.remove(fp)
                        removed += 1
                    except OSError:
                        pass
            if removed or kept:
                on_log('旧版清理（' + aid + '）：删除旧程序文件 ' + str(removed) + ' 个，保留用户文件 ' + str(kept) + ' 个')

    def _stash_local_dbs(plan, on_log):
        import os
        moved = []
        dbdir = os.path.join(plan.target_dir('finder'), 'data', 'db')
        if os.path.isdir(dbdir):
            for nm in ('local_files.db',):
                fp = os.path.join(dbdir, nm)
                if os.path.isfile(fp):
                    tmp = fp + '.cathaykeep'
                    try:
                        if os.path.exists(tmp):
                            os.remove(tmp)
                        os.replace(fp, tmp)
                        moved.append((fp, tmp))
                    except OSError:
                        pass
        if moved:
            on_log('保留现有本地索引库：' + '、'.join(os.path.basename(a) for a, _ in moved) + '（一律不覆盖）')
        return moved

    def _restore_local_dbs(moved, on_log):
        import os
        for fp, tmp in moved:
            try:
                if os.path.exists(fp):
                    os.remove(fp)
                os.replace(tmp, fp)
            except OSError:
                pass
        if moved:
            on_log('已恢复现有本地索引库：' + '、'.join(os.path.basename(a) for a, _ in moved))

    total = sum(unit_mb(k, plan, p) for k, p in units)
    acc = 0.0
    on_log('安装顺序：' + ' → '.join(UNIT_LABELS[k] for k, _ in units))
    for kind, payload in units:
        w = unit_mb(kind, plan, payload)
        lo = acc / total * 100.0
        acc += w
        hi = acc / total * 100.0
        if cancel_cb and cancel_cb():
            raise Cancelled()
        on_log('—— 开始安装 ' + UNIT_LABELS[kind] + ' ——')
        try:
            _clean_old(kind, plan, pkgs, on_log)
        except Exception as e:
            on_log('旧版清理跳过：' + str(e))
        if kind == 'plus':
            _run_plus(plan, pkgs['plus'], lo, hi, on_progress, on_log, cancel_cb)
        elif kind == 'pro':
            _run_pro(plan, pkgs['pro'], lo, hi, on_progress, on_log, cancel_cb)
        elif kind == 'finder':
            _moved = _stash_local_dbs(plan, on_log)
            try:
                _run_finder(plan, pkgs, lo, hi, on_progress, on_log, cancel_cb)
            finally:
                _restore_local_dbs(_moved, on_log)
        elif kind == 'hub':
            _run_hub(plan, pkgs['hub'], lo, hi, on_progress, on_log, cancel_cb)
        on_progress(hi, UNIT_LABELS[kind] + ' 完成')
    on_progress(100, '全部完成')
'''


def pick_code(src: str, name: str) -> types.CodeType:
    top = compile(src, "suite.py", "exec")
    for c in top.co_consts:
        if isinstance(c, types.CodeType) and c.co_name == name:
            return c
    raise RuntimeError(f"编译后找不到 {name}")


NEW_SCAN_SRC = r'''
def scan_packages(exe_path):
    _r = E.scan_packages(exe_path)
    globals()['_LAST_PKGS'] = _r
    return _r
'''


def patch_suite(co_old: types.CodeType) -> types.CodeType:
    new_init = pick_code(NEW_INIT_SRC, "__init__")
    new_run = pick_code(NEW_RUN_SRC, "_run_plus")
    new_install = pick_code(NEW_INSTALL_SRC, "install")
    new_scan = pick_code(NEW_SCAN_SRC, "scan_packages")
    consts = list(co_old.co_consts)
    hit_init = hit_run = hit_install = hit_scan = False
    for i, c in enumerate(consts):
        if isinstance(c, types.CodeType) and c.co_name == "Plan":
            cc = list(c.co_consts)
            for j, k in enumerate(cc):
                if isinstance(k, types.CodeType) and k.co_name == "__init__":
                    cc[j] = new_init
                    hit_init = True
            consts[i] = c.replace(co_consts=tuple(cc))
        elif isinstance(c, types.CodeType) and c.co_name == "_run_plus":
            consts[i] = new_run
            hit_run = True
        elif isinstance(c, types.CodeType) and c.co_name == "install":
            consts[i] = new_install
            hit_install = True
        elif isinstance(c, types.CodeType) and c.co_name == "scan_packages":
            consts[i] = new_scan
            hit_scan = True
    if not (hit_init and hit_run and hit_install and hit_scan):
        raise RuntimeError(f"替换失败：init={hit_init} run={hit_run} install={hit_install} scan={hit_scan}")
    return co_old.replace(co_consts=tuple(consts))


def patch_pyz_for_suite(pyz_bytes: bytes) -> bytes:
    toc_off = struct.unpack_from("!I", pyz_bytes, 8)[0]
    toc = marshal.loads(pyz_bytes[toc_off:])
    typ, off, ln = toc["suite"]
    co = marshal.loads(zlib.decompress(pyz_bytes[off:off + ln]))
    new_co = patch_suite(co)
    new_blob = zlib.compress(marshal.dumps(new_co), 9)
    new_toc = {}
    out = bytearray(pyz_bytes[:12])
    for name in sorted(toc):
        t, o, l = toc[name]
        blob = new_blob if name == "suite" else pyz_bytes[o:o + l]
        new_toc[name] = (t, len(out), len(blob))
        out += blob
    new_toc_off = len(out)
    out += marshal.dumps(new_toc)
    struct.pack_into("!I", out, 8, new_toc_off)
    return bytes(out)


def patch_exe(src: str, dst: str):
    data = open(src, "rb").read()
    info = P.read_archive(data)
    pyz_e = next(e for e in info["entries"] if e["name"] == "PYZ.pyz")
    old_pyz = data[info["start"] + pyz_e["off"]:info["start"] + pyz_e["off"] + pyz_e["clen"]]
    new_pyz = patch_pyz_for_suite(old_pyz)
    new_entries = []
    for e in info["entries"]:
        ne = dict(e)
        if e is pyz_e:
            ne["blob"] = new_pyz
            ne["clen"] = len(new_pyz)
            ne["ulen"] = len(new_pyz)
            ne["cflag"] = 0
        else:
            ne["blob"] = data[info["start"] + e["off"]:info["start"] + e["off"] + e["clen"]]
        new_entries.append(ne)
    out = P.build_archive(data, info, new_entries)
    open(dst, "wb").write(out)
    print(f"patched suite: {dst} ({len(out)} bytes, PYZ {len(old_pyz)} -> {len(new_pyz)})")


if __name__ == "__main__":
    src = sys.argv[1]
    dst = sys.argv[2]
    patch_exe(src, dst)
