# -*- coding: utf-8 -*-
"""修补全家桶：
1. suite 模块 home_exe()：优先用本地已安装的 CathayHome（注册表 CathayPLUS.home → InstallLocation），
   不存在再回退 root_dir\\CathayHome\\CathayHome.exe —— 满足「本地已有且无需更新时直接调用本地 HOME」。
2. suite_wizard 的 SuiteState._is_user：把 CathayHome 的运行数据 `_internal/data/` 视为用户数据，
   不参与“内容一致（相同版本）”比对 —— 否则跑过一次 CathayHome 后 cache.json/config.json 变动，
   home 永远被判“有变化”，从而被默认勾选重装。
3. 欢迎页“检测到已安装”说明文案：补充「为何需要覆盖升级」——版本不同才升级、版本相同默认沿用本地。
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

NEW_HOME_EXE = r'''
def home_exe(root_dir):
    try:
        loc = installed_locations().get('home') or ''
    except Exception:
        loc = ''
    if loc:
        p1 = os.path.join(loc, HOME_EXE)
        if os.path.isfile(p1):
            return p1
    p = os.path.join(root_dir, HOME_DIR, HOME_EXE)
    if os.path.isfile(p):
        return p
    return None
'''

NEW_IS_USER_SRC = r'''
def _outer(_UF):
    def _is_user(rel, cid):
        r = str(rel).replace('\\', '/').strip('/').lower()
        if cid == 'home' and r.startswith('_internal/data/'):
            return True
        for u in _UF.get(cid, ()):
            raw = str(u).replace('\\', '/').strip().lower()
            uu = raw.strip('/')
            if not uu:
                continue
            if raw.endswith('/'):
                if r.startswith(uu + '/'):
                    return True
            elif r == uu:
                return True
        return False
    return _is_user
'''

NEW_IGNORED_SRC = r'''
def _outer(_is_user):
    def _ignored(rel, cid):
        r = str(rel).replace('\\', '/').strip('/').lower()
        if not r:
            return True
        base = r.rsplit('/', 1)[-1]
        if base == 'version.json':
            return True
        if base.endswith('.log') or '.log.' in base or base.endswith('.faulthandler'):
            return True
        if base in ('7za.exe', 'cathayfindersetup.exe'):
            return True
        if r.startswith('logs/') or '/logs/' in r:
            return True
        if r.startswith('runtime/incoming/'):
            return True
        if base.endswith(('.db-wal', '.db-shm', '.db-journal', '.db.bak', '.tmp', '.bak')):
            return True
        if base == '.cathay_owner':
            return True
        if _is_user(rel, cid):
            return True
        return False
    return _ignored
'''

NEW_DETECT_SAME_SRC = r'''
def _outer(_exp_ver, _installed_ver, _pkg_specs, _same_pkgs, self):
    def _detect_same():
        _ref = (_exp_ver, _installed_ver, _pkg_specs, _same_pkgs, self)
        same = {}
        try:
            for comp in S.COMPONENTS:
                cid = comp.get('id') or ''
                if not cid:
                    continue
                loc = getattr(getattr(self, 'plan', None), 'locked', {}).get(cid) or ''
                if not loc or not os.path.isdir(loc):
                    continue
                got = str(comp.get('_old_ver') or '').strip()
                exp = str(comp.get('_new_ver') or '').strip()
                if got and exp and got.lstrip('vV') == exp.lstrip('vV'):
                    # CathayFinder 特例：公开版与标准版的唯一区别 = 安装目录里有没有
                    # 标准版扩展数据包独有的那几个文件；缺（且本次带了扩展包）→ 即使
                    # 版本号相同也要勾选安装，把扩展书目库补进去
                    if cid == 'finder':
                        try:
                            _pkgs = getattr(self, 'pkgs', None) or {}
                            _xp = _pkgs.get('extra')
                            if _xp:
                                _files = []
                                try:
                                    for _it in (E.list_archive_details(_xp) or []):
                                        _r = str(_it[0]).replace('\\', '/').strip('/')
                                        _sz = int(_it[1] or 0)
                                        if _sz <= 0:
                                            continue
                                        if _r.rsplit('/', 1)[-1].lower() == 'version.json':
                                            continue
                                        _files.append(_r)
                                except Exception:
                                    _files = []
                                if not _files:
                                    _files = ['data/db/aliyun.db', 'data/db/baidu_pan.db']
                                _need = False
                                for _r in _files:
                                    if not os.path.isfile(os.path.join(loc, _r.replace('/', os.sep))):
                                        _need = True
                                        break
                                if _need:
                                    continue
                        except Exception:
                            pass
                    same[cid] = loc
        except Exception:
            pass
        return same
    return _detect_same
'''

NEW_SAME_PKGS_SRC = r'''
def _outer(_crc_of, _ignored, _load_pkg, _pkg_filtered):
    def _same_pkgs(cid, loc, specs):
        try:
            files = {}
            for _pp, _pref in specs:
                _allf = _load_pkg(_pp)
                if _allf is None:
                    return False
                _part = _pkg_filtered(_allf, _pref)
                if not _part:
                    return False
                files.update(_part)
            if not files:
                return False
            for _rel, _meta in files.items():
                if _ignored(_rel, cid):
                    continue
                _fp = os.path.join(loc, _rel.replace('/', os.sep))
                try:
                    _st = os.stat(_fp)
                except OSError:
                    return False
                _sz, _mt, _crc = _meta
                if _st.st_size != _sz:
                    return False
                if _mt is not None and abs(_st.st_mtime - _mt) > 2.0:
                    continue
                if not _crc:
                    # 空文件（0 字节）7za 不给 CRC：大小已核对一致，视为相同
                    if _sz == 0:
                        continue
                    return False
                if _crc_of(_fp) != _crc:
                    return False
            _base = loc.rstrip('\\/')
            _bl = len(_base) + 1
            _stack = [_base]
            while _stack:
                _d = _stack.pop()
                try:
                    _it = os.scandir(_d)
                except OSError:
                    return False
                with _it:
                    for _de in _it:
                        _isd = _de.is_dir(follow_symlinks=False)
                        if _isd:
                            _stack.append(_de.path)
                            continue
                        _rel = _de.path[_bl:].replace('\\', '/').lower()
                        if _rel in files:
                            continue
                        if _ignored(_rel, cid):
                            continue
                        return False
            return True
        except Exception:
            return False
    return _same_pkgs
'''

NEW_SYNC_HOME_SRC = r'''
def _sync_home_box(self):
    root = self.st.plan.parent_of('home')
    has_home = bool(S.home_exe(root))
    n = S.installed_count(S.plan_dirs(self.st.plan)) if has_home else 0
    self.chk_home.setVisible(True)
    self.chk_home.setEnabled(has_home)
    self.chk_home.setChecked(bool(has_home and n >= 2))
'''

OLD_TEXT = '。这些软件本次只能在原位置覆盖更新；未安装的软件可以自选位置。要换目录请先卸载旧版再装。'
NEW_TEXT = ('。版本与本次数据包不同的软件将原地覆盖升级到新版（清理旧版程序文件、保留个人数据与设置）；'
            '版本相同且文件无变化的默认不勾选、直接沿用本地版本。未安装的软件可自选位置；要换目录请先卸载旧版再装。')


def _pick_code(src: str, name: str) -> types.CodeType:
    top = compile(src, "<patch>", "exec")
    for c in top.co_consts:
        if isinstance(c, types.CodeType):
            if c.co_name == name:
                return c
            for d in c.co_consts:
                if isinstance(d, types.CodeType) and d.co_name == name:
                    return d
    raise RuntimeError(f"找不到 {name}")


def _patch_suite_co(co: types.CodeType) -> types.CodeType:
    new_home = _pick_code(NEW_HOME_EXE, "home_exe")
    consts = list(co.co_consts)
    hit = False
    for i, c in enumerate(consts):
        if isinstance(c, types.CodeType) and c.co_name == "home_exe":
            consts[i] = new_home
            hit = True
    if not hit:
        raise RuntimeError("suite 中找不到 home_exe")
    return co.replace(co_consts=tuple(consts))


def _patch_wizard_co(co: types.CodeType) -> types.CodeType:
    new_is_user = _pick_code(NEW_IS_USER_SRC, "_is_user")
    new_sync = _pick_code(NEW_SYNC_HOME_SRC, "_sync_home_box")
    new_ignored = _pick_code(NEW_IGNORED_SRC, "_ignored")
    new_same = _pick_code(NEW_SAME_PKGS_SRC, "_same_pkgs")
    new_detect = _pick_code(NEW_DETECT_SAME_SRC, "_detect_same")
    hit_user = hit_text = hit_sync = hit_ignored = hit_same = hit_detect = False

    def walk(c: types.CodeType) -> types.CodeType:
        nonlocal hit_user, hit_text, hit_sync, hit_ignored, hit_same, hit_detect
        consts = list(c.co_consts)
        for i, k in enumerate(consts):
            if isinstance(k, types.CodeType):
                if k.co_name == "SuiteState":
                    sub = list(k.co_consts)
                    for j, m in enumerate(sub):
                        if isinstance(m, types.CodeType) and m.co_name == "__init__":
                            inner = list(m.co_consts)
                            for x, y in enumerate(inner):
                                if isinstance(y, types.CodeType) and y.co_name == "_is_user":
                                    inner[x] = new_is_user
                                    hit_user = True
                                elif isinstance(y, types.CodeType) and y.co_name == "_ignored":
                                    inner[x] = new_ignored
                                    hit_ignored = True
                                elif isinstance(y, types.CodeType) and y.co_name == "_same_pkgs":
                                    inner[x] = new_same
                                    hit_same = True
                                elif isinstance(y, types.CodeType) and y.co_name == "_detect_same":
                                    inner[x] = new_detect
                                    hit_detect = True
                            sub[j] = m.replace(co_consts=tuple(inner))
                    consts[i] = k.replace(co_consts=tuple(sub))
                elif k.co_name == "WelcomePage":
                    sub = list(k.co_consts)
                    for j, m in enumerate(sub):
                        if isinstance(m, types.CodeType) and m.co_name == "__init__":
                            inner = list(m.co_consts)
                            for x, y in enumerate(inner):
                                if isinstance(y, str) and y == OLD_TEXT:
                                    inner[x] = NEW_TEXT
                                    hit_text = True
                                elif isinstance(y, str) and y == NEW_TEXT:
                                    hit_text = True
                            sub[j] = m.replace(co_consts=tuple(inner))
                    consts[i] = k.replace(co_consts=tuple(sub))
                elif k.co_name == "FinishPage":
                    sub = list(k.co_consts)
                    for j, m in enumerate(sub):
                        if isinstance(m, types.CodeType) and m.co_name == "_sync_home_box":
                            sub[j] = new_sync
                            hit_sync = True
                    consts[i] = k.replace(co_consts=tuple(sub))
                else:
                    nc = walk(k)
                    if nc is not k:
                        consts[i] = nc
        return c.replace(co_consts=tuple(consts)) if consts != list(c.co_consts) else c

    new_co = walk(co)
    if not (hit_user and hit_text and hit_sync and hit_ignored and hit_same and hit_detect):
        raise RuntimeError(f"suite_wizard 替换失败：_is_user={hit_user} _ignored={hit_ignored} 文案={hit_text} sync={hit_sync} same={hit_same} detect={hit_detect}")
    return new_co


def patch_exe(src: str, dst: str) -> None:
    data = open(src, "rb").read()
    info = P.read_archive(data)
    entries = info["entries"]
    pyz_e = next(e for e in entries if e["name"] == "PYZ.pyz")
    sw_e = next(e for e in entries if e["name"] == "suite_wizard")

    # 1) suite 模块（PYZ 内）
    old_pyz = data[info["start"] + pyz_e["off"]:info["start"] + pyz_e["off"] + pyz_e["clen"]]
    toc = marshal.loads(old_pyz[struct.unpack_from("!I", old_pyz, 8)[0]:])
    t, o, l = toc["suite"]
    co = marshal.loads(zlib.decompress(old_pyz[o:o + l]))
    new_co = _patch_suite_co(co)
    blob = zlib.compress(marshal.dumps(new_co), 9)
    new_toc = {}
    out = bytearray(old_pyz[:12])
    for name in sorted(toc):
        tt, oo, ll = toc[name]
        b = blob if name == "suite" else old_pyz[oo:oo + ll]
        new_toc[name] = (tt, len(out), len(b))
        out += b
    toc_off = len(out)
    out += marshal.dumps(new_toc)
    struct.pack_into("!I", out, 8, toc_off)
    new_pyz = bytes(out)

    # 2) suite_wizard 脚本条目（归档）
    raw = data[info["start"] + sw_e["off"]:info["start"] + sw_e["off"] + sw_e["clen"]]
    sw_co = marshal.loads(zlib.decompress(raw) if sw_e["cflag"] else raw)
    sw_new = _patch_wizard_co(sw_co)
    sw_blob = zlib.compress(marshal.dumps(sw_new), 9)

    new_entries = []
    for e in entries:
        ne = dict(e)
        if e is pyz_e:
            ne["blob"] = new_pyz
            ne["clen"] = len(new_pyz)
            ne["ulen"] = len(new_pyz)
            ne["cflag"] = 0
        elif e is sw_e:
            ne["blob"] = sw_blob
            ne["clen"] = len(sw_blob)
            ne["ulen"] = len(marshal.dumps(sw_new))
            ne["cflag"] = 1
        else:
            ne["blob"] = data[info["start"] + e["off"]:info["start"] + e["off"] + e["clen"]]
        new_entries.append(ne)
    out_file = P.build_archive(data, info, new_entries)
    open(dst, "wb").write(out_file)
    print(f"已生成：{dst}（{len(out_file)} 字节）")


if __name__ == "__main__":
    patch_exe(sys.argv[1], sys.argv[2])
