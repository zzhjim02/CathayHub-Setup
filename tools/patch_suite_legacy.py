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
'''

NEW_RUN_SRC = r'''
def _run_plus(plan, pkg, lo, hi, on_progress, on_log, cancel_cb):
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


def pick_code(src: str, name: str) -> types.CodeType:
    top = compile(src, "suite.py", "exec")
    for c in top.co_consts:
        if isinstance(c, types.CodeType) and c.co_name == name:
            return c
    raise RuntimeError(f"编译后找不到 {name}")


def patch_suite(co_old: types.CodeType) -> types.CodeType:
    new_init = pick_code(NEW_INIT_SRC, "__init__")
    new_run = pick_code(NEW_RUN_SRC, "_run_plus")
    consts = list(co_old.co_consts)
    hit_init = hit_run = False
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
    if not (hit_init and hit_run):
        raise RuntimeError(f"替换失败：init={hit_init} run={hit_run}")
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
