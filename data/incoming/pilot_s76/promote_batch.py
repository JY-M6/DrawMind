"""批量把已校准草案 promote 成真值（必须由两名真实复核人签字）。

只做一件事：对每份草案调用 tools/annotation_draft.py promote，
把 reviewers / label_version / review_status 按契约写好，再逐份跑 gate 复验。

硬性约束（不满足就停，不猜、不代签）：
  - 至少两名 reviewer，且都必须与 annotator 不同（promote 自己会拒绝自复核）
  - reviewer 名不能是占位符（probe/dummy/placeholder/test 之类）
  - 任一份失败就整批不发布：先签到暂存目录、逐份过 gate，全批通过才写正式目录，
    不会留下「第一份已签字、第二份失败」的半批真值
  - 正式目录已有同名文件时默认拒绝覆盖，确认要覆盖加 --force
  - 不加 --force 用原子的「不覆盖写入」发布：即使别的批次在 gate 之后、
    发布之前抢先写入同名真值，也只会失败并回滚，不会覆盖别人的成果
  - 同一个正式目录的所有签发（普通 / --force）共用一把 OS 级进程间锁
    （flock / msvcrt，进程退出自动释放），覆盖 staging → gate → 发布 → 回滚
    全程；不看时间戳、不接管活锁，避免 A 回滚时按路径删掉 B 的成果
  - 发布/回滚阶段任何失败都不销毁旧真值：恢复不了就把备份转移到
    data/incoming/.promote_recovery_<时间>/ 并写明恢复路径

用法：
  python promote_batch.py --reviewer 张三 --reviewer 李四              # 只打印命令（默认）
  python promote_batch.py --reviewer 张三 --reviewer 李四 --commit     # 真正签发
  python promote_batch.py --reviewer 张三 --reviewer 李四 --commit --out-dir ../truth
  python promote_batch.py ... --commit --force                        # 覆盖已存在的真值
  python promote_batch.py ... --commit --scope-file ../review_scope_batch1.json
      # 只签发名单里的零件号，避免把没复核过的图一起签成真值
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

try:
    import fcntl                      # POSIX：进程退出时内核自动释放
except ImportError:                   # pragma: no cover - Windows 走 msvcrt
    fcntl = None
try:
    import msvcrt                     # Windows：字节范围锁，同样随进程退出释放
except ImportError:                   # pragma: no cover - Linux 走 fcntl
    msvcrt = None

REPO = pathlib.Path(__file__).resolve().parents[3]
TOOL = REPO / "tools" / "annotation_draft.py"
# 前缀匹配，避免 probe_B / test-1 / dummy2 这类漏网；纯字母 b/c/a/x 也拦
PLACEHOLDER = re.compile(
    r"^(probe|dummy|placeholder|fake|mock|sample|example|test|tmp|temp|todo|xxx|foo|bar)"
    r"([-_ .]?\w*)?$|^[abcx]$", re.I)


LOCK_WAIT = 300.0     # 等另一批次放行的最长秒数


class _HeldLock:
    """一把仍被本进程持有的 OS 文件锁；关掉 fd 就等于放行。"""

    __slots__ = ("path", "fd")

    def __init__(self, path: pathlib.Path, fd: int) -> None:
        self.path = path
        self.fd = fd


def _promote_cmd(draft: pathlib.Path, out: pathlib.Path, reviewers: list[str]) -> list[str]:
    cmd = [sys.executable, str(TOOL), "promote", "--draft", str(draft)]
    for r in reviewers:
        cmd += ["--reviewer", r]
    return cmd + ["--out", str(out)]


def _os_lock(fd: int) -> None:
    """非阻塞地拿 OS 级锁；进程被 kill 时由系统自动释放，无需接管逻辑。"""
    os.lseek(fd, 0, os.SEEK_SET)
    if fcntl is not None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    elif msvcrt is not None:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        raise OSError("当前平台没有可用的进程间文件锁，拒绝并发签发")


def _os_unlock(fd: int) -> None:
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_UN)
        elif msvcrt is not None:
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    except OSError:
        pass


def _acquire_lock(lock: pathlib.Path, wait: float = LOCK_WAIT) -> _HeldLock | None:
    """进程间互斥：同一正式目录一次只允许一个批次处于发布/回滚阶段。

    互斥只由 OS 文件锁保证（flock / msvcrt 字节锁），不看锁文件内容、不按
    时间戳接管：持锁进程只要还活着就永不被撤销；进程退出则由系统自动释放。
    锁文件里的 pid/at 仅供人工排查，留着不删；任何等待分支都先检查 deadline。
    """
    lock = pathlib.Path(lock)         # 允许调用方传 str，避免 .parent 抛 AttributeError
    if fcntl is None and msvcrt is None:
        print("拒绝：当前平台没有可用的进程间文件锁，不肯并发签发", file=sys.stderr)
        return None
    lock.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock, os.O_CREAT | os.O_RDWR, 0o644)
    # Windows 的字节范围锁要求文件至少 1 字节；只在空文件时幂等补齐
    if os.fstat(fd).st_size == 0:
        try:
            os.ftruncate(fd, 1)
        except OSError:
            pass
    deadline = time.monotonic() + max(0.0, wait)
    while True:
        try:
            _os_lock(fd)
        except OSError:
            if time.monotonic() >= deadline:
                os.close(fd)
                print(f"拒绝：{lock} 被另一批次持有超过 {wait:.0f} 秒，"
                      f"不肯并发签发（等对方跑完再重试，不要删锁文件）", file=sys.stderr)
                return None
            time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))
            continue
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, f"pid={os.getpid()}\nat={time.time():.3f}\n".encode("utf-8"))
        except OSError:
            pass                     # 诊断信息写不进去不影响互斥
        return _HeldLock(lock, fd)


def _release_lock(held: _HeldLock | None) -> None:
    """解锁并关闭 fd；不删锁文件——文件存在与否不代表仍被锁定。"""
    if held is None:
        return
    _os_unlock(held.fd)
    try:
        os.close(held.fd)
    except OSError:
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=pathlib.Path,
                    default=REPO / "data" / "incoming" / "calibrated")
    ap.add_argument("--out-dir", type=pathlib.Path,
                    default=REPO / "data" / "incoming" / "truth")
    ap.add_argument("--reviewer", action="append", required=True,
                    help="复核人标识；至少两个，且与标注者不同")
    ap.add_argument("--commit", action="store_true",
                    help="真正写盘。默认只打印命令（dry-run），防止误签出假真值")
    ap.add_argument("--force", action="store_true",
                    help="正式目录已有同名文件时覆盖（默认拒绝）")
    ap.add_argument("--scope-file", type=pathlib.Path,
                    help="只签发名单内的零件号/文件名（JSON 字符串数组），防止签出未复核的图")
    ap.add_argument("--lock-timeout", type=float, default=LOCK_WAIT,
                    help=f"等待另一批次释放发布锁的最长秒数（默认 {LOCK_WAIT:.0f}）")
    args = ap.parse_args()

    reviewers = [r.strip() for r in args.reviewer if r.strip()]
    if len(set(reviewers)) < 2:
        print("拒绝：需要两名不同的复核人")
        return 2
    bad = [r for r in reviewers if PLACEHOLDER.match(r)]
    if bad:
        print(f"拒绝：{bad} 看起来是占位符，签字必须是真实的人")
        return 2

    files = sorted(args.src.glob("*.jsonl"))
    if args.scope_file:
        wanted = json.loads(args.scope_file.read_text(encoding="utf-8"))
        if not isinstance(wanted, list) or not all(isinstance(x, str) for x in wanted):
            print("拒绝：--scope-file 必须是 JSON 字符串数组")
            return 2

        def keys_of(f: pathlib.Path) -> set[str]:
            return {f.name, f.stem, f.name.split("_")[0]}

        matched = {x: [f for f in files if x in keys_of(f)] for x in wanted}
        ambiguous = {x: [f.name for f in ms] for x, ms in matched.items() if len(ms) > 1}
        if ambiguous:
            print("拒绝：名单项匹配到多份草案，请写明确完整文件名，不肯替你选：")
            for x, names in ambiguous.items():
                print(f"  {x} -> {', '.join(names)}")
            return 2
        missing = [x for x, ms in matched.items() if not ms]
        if missing:
            print(f"拒绝：名单里的 {missing} 在 {args.src} 找不到，不肯猜")
            return 2
        files = sorted({f for ms in matched.values() for f in ms}, key=lambda p: p.name)
        print(f"签发范围：{len(files)} 份（名单 {args.scope_file.name}）")
    if not files:
        print(f"没有找到草案：{args.src}")
        return 2

    annotators = set()
    for f in files:
        row = json.loads(f.read_text(encoding="utf-8").strip())
        annotators.add(row.get("annotator", ""))
    clash = annotators & set(reviewers)
    if clash:
        print(f"拒绝：复核人 {sorted(clash)} 就是标注者本人，promote 不接受自复核")
        return 2
    print(f"标注者：{sorted(annotators)}｜复核人：{reviewers}｜草案：{len(files)} 份")

    if not args.commit:
        for f in files:
            print("  " + " ".join(_promote_cmd(f, args.out_dir / f.name, reviewers)))
        print("\n（未加 --commit，只打印命令，未写任何文件）")
        return 0

    existing = [f.name for f in files if (args.out_dir / f.name).exists()]
    if existing and not args.force:
        print(f"拒绝：正式目录已有 {len(existing)} 份同名真值"
              f"（{', '.join(existing[:3])}{'…' if len(existing) > 3 else ''}），"
              f"确认覆盖请加 --force")
        return 2

    # 先签到暂存目录再逐份过 gate：任何一份失败都整批不发布，
    # 正式目录在整个过程中不被写入，避免留下半批「已签字」真值。
    args.out_dir.parent.mkdir(parents=True, exist_ok=True)
    lock = args.out_dir.parent / f".{args.out_dir.name}.promote.lock"
    held = _acquire_lock(lock, args.lock_timeout)
    if held is None:
        return 2
    staging = pathlib.Path(tempfile.mkdtemp(prefix=".promote_stage_",
                                            dir=str(args.out_dir.parent)))
    staged: list[pathlib.Path] = []
    failed: list[tuple[str, list[str]]] = []
    keep_staging = False          # 备份转移失败时，暂存目录必须留着，不能删
    try:
        for f in files:
            tmp = staging / f.name
            p = subprocess.run(_promote_cmd(f, tmp, reviewers),
                               capture_output=True, text=True)
            if p.returncode != 0:
                failed.append((f.name, (p.stderr or p.stdout).strip().splitlines()[-1:]))
                print(f"[失败] {f.name}: {(p.stderr or p.stdout).strip()[:120]}")
                continue
            g = subprocess.run([sys.executable, str(TOOL), "gate", "--draft", str(tmp)],
                               capture_output=True, text=True)
            if g.returncode != 0:
                failed.append((f.name, g.stderr.strip().splitlines()[:2]))
                print(f"[gate 未过] {f.name}")
                continue
            staged.append(tmp)
            print(f"[通过] {f.name}")

        if failed:
            print(f"\n{len(failed)} 份失败，整批不发布；{args.out_dir} 未写入任何文件：")
            for n, why in failed[:8]:
                print("  -", n, why)
            return 1

        args.out_dir.mkdir(parents=True, exist_ok=True)
        # 发布前再查一次：gate 跑的是子进程，耗时窗口里可能有别的批次写入。
        # 真正的安全保证在下面的原子不覆盖写入，这里只是给个清楚的拒绝理由。
        if not args.force:
            late = [f.name for f in files if (args.out_dir / f.name).exists()]
            if late:
                print(f"拒绝：发布前发现正式目录已有同名真值 {late}，"
                      f"可能有另一批次并发写入；不加 --force 不覆盖")
                return 2
        published: list[pathlib.Path] = []
        backups: dict[pathlib.Path, pathlib.Path] = {}
        try:
            for tmp in staged:
                target = args.out_dir / tmp.name
                # 同名目录会让覆盖/链接都失败；此时前几份已经发布，
                # 所以发布阶段也必须能整体回滚，不能只靠「全批 gate 通过」。
                if target.is_dir():
                    raise OSError(f"{target} 是目录，不能当真值文件覆盖")
                if args.force:
                    # 显式覆盖：先把旧真值备份走，失败时可原样恢复
                    if target.exists():
                        backup = staging / (tmp.name + ".bak")
                        os.replace(target, backup)
                        backups[target] = backup
                    os.replace(tmp, target)
                else:
                    # 原子的不覆盖写入：目标已存在就抛 FileExistsError，
                    # 不会覆盖 gate 之后别的批次刚写进来的同名真值。
                    os.link(tmp, target)
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass  # 暂存目录稍后统一清理，正式文件已经完整
                published.append(target)
        except OSError as error:
            # 回滚到发布前的状态：删掉本轮新写入的，恢复被覆盖的旧真值。
            # 每一步都单独兜底：Windows 上恢复被拒绝时，绝不能让 finally 把
            # 唯一一份旧真值备份一起删掉（评审 11-08 第三轮复现）。
            problems: list[str] = []
            for target in published:
                try:
                    target.unlink(missing_ok=True)
                except OSError as e:
                    problems.append(f"本轮新文件 {target.name} 未能删除：{e}")
            for target, backup in backups.items():
                try:
                    os.replace(backup, target)
                except OSError as e:
                    problems.append(f"旧真值 {target.name} 恢复失败：{e}")

            if problems:
                recovery = (args.out_dir.parent
                            / f".promote_recovery_{time.strftime('%Y%m%d_%H%M%S')}_{os.getpid()}")
                try:
                    recovery.mkdir(parents=True, exist_ok=True)
                    detail = []
                    for target, backup in backups.items():
                        if backup.exists():
                            dest = recovery / backup.name
                            shutil.copy2(backup, dest)
                            detail.append({"恢复到": str(target), "备份文件": str(dest)})
                    (recovery / "恢复说明.json").write_text(
                        json.dumps({
                            "说明": "发布失败且自动回滚未完成；这些是旧真值备份，请人工核对后放回目标路径",
                            "失败原因": str(error),
                            "回滚未完成项": problems,
                            "备份": detail,
                        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                    print(f"\n[严重] 回滚未完成，旧真值备份已保留：{recovery}", file=sys.stderr)
                    print(f"       恢复路径见 {recovery / '恢复说明.json'}", file=sys.stderr)
                except OSError as e:
                    keep_staging = True
                    print(f"\n[严重] 备份转移也失败（{e}），暂存目录保留不删：{staging}",
                          file=sys.stderr)
                for line in problems:
                    print("  - " + line, file=sys.stderr)
                print(f"\n发布阶段失败：{error}", file=sys.stderr)
            else:
                if isinstance(error, FileExistsError):
                    print(f"\n发布阶段检测到另一批次已写入同名真值，本批未覆盖、已回滚：{error}",
                          file=sys.stderr)
                else:
                    print(f"\n发布阶段失败，已回滚，正式目录保持原样：{error}", file=sys.stderr)
            return 1
        print(f"\n全部 {len(staged)} 份已签发生成 → {args.out_dir}")
        return 0
    finally:
        if not keep_staging:
            shutil.rmtree(staging, ignore_errors=True)
        _release_lock(held)   # 发布 + 回滚全程持锁，避免误删别的批次的成果


if __name__ == "__main__":
    sys.exit(main())
