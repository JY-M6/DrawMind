"""签字链路的回归：来源不能被覆盖，批量签发不能留半批真值。

两条都不是理论风险，是评审在隔离草案上复现出来的：
  - promote 先把 annotation_source 改成 human_verified，再读它写 promoted_from，
    结果「来自机器预标注」这条来源链被抹成 human_verified；
  - promote_batch 逐份往正式目录写，第二份 gate 不过时第一份已落盘为已签字真值。
"""

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PYTHON = sys.executable
TOOL = REPO / "tools" / "annotation_draft.py"
BATCH = REPO / "data" / "incoming" / "pilot_s76" / "promote_batch.py"
REVIEWERS = ("复核人甲", "复核人乙")


def _run(*arguments: str):
    return subprocess.run(
        [PYTHON, *arguments],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _draft(sample_id: str, source: str = "human_draft", coarse: bool = False) -> dict:
    return {
        "sample_id": sample_id,
        "image": f"{sample_id}.png",
        "image_width": 100,
        "image_height": 100,
        "box_space": "normalized",
        "annotation_source": source,
        "annotator": "标注员甲",
        "review_status": "unreviewed",
        "reviewers": [],
        "label_version": 0,
        "fields": {},
        "engineering_items": [
            {
                "type": "linear",
                "raw_text": "174",
                "value": 174.0,
                "unit": None,
                "confidence": "medium",
                "box": [0.1, 0.1, 0.2, 0.2],
                "box_precision": "coarse" if coarse else "manual",
                "box_source": "human",
                "region": "drawing_area",
                "note": "",
                "review_status": "unreviewed",
            }
        ],
        "extra_observations": [],
    }


def _write(path: Path, row: dict) -> Path:
    path.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def _promote(source: str, base: Path) -> dict:
    draft = _write(base / "draft.jsonl", _draft("s1", source=source))
    out = base / "truth.jsonl"
    result = _run(str(TOOL), "promote", "--draft", str(draft),
                  "--reviewer", REVIEWERS[0], "--reviewer", REVIEWERS[1],
                  "--out", str(out))
    assert result.returncode == 0, result.stderr
    return json.loads(out.read_text(encoding="utf-8").strip())


def test_promote_records_original_source_not_verified(tmp_path):
    """promoted_from 记的是草案来源，不是覆盖后的 human_verified。"""
    promoted = _promote("agent_textlayer_draft", tmp_path)
    assert promoted["annotation_source"] == "human_verified"
    assert promoted["promoted_from"] == "agent_textlayer_draft"
    assert promoted["label_version"] == 1


def test_promote_keeps_human_draft_source(tmp_path):
    promoted = _promote("human_draft", tmp_path)
    assert promoted["promoted_from"] == "human_draft"


def test_batch_promote_writes_nothing_when_one_file_fails(tmp_path):
    """第二份含粗框 → 整批不发布，正式目录一份都不该有。"""
    src = tmp_path / "src"
    src.mkdir()
    _write(src / "01_ok.jsonl", _draft("s1"))
    _write(src / "02_coarse.jsonl", _draft("s2", coarse=True))
    out = tmp_path / "truth"

    result = _run(str(BATCH), "--src", str(src), "--out-dir", str(out),
                  "--reviewer", REVIEWERS[0], "--reviewer", REVIEWERS[1], "--commit")

    assert result.returncode == 1, result.stdout
    assert list(out.glob("*.jsonl")) == []
    assert "未写入任何文件" in result.stdout


def test_batch_promote_publishes_whole_batch_on_success(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    _write(src / "01_ok.jsonl", _draft("s1"))
    _write(src / "02_ok.jsonl", _draft("s2"))
    out = tmp_path / "truth"

    result = _run(str(BATCH), "--src", str(src), "--out-dir", str(out),
                  "--reviewer", REVIEWERS[0], "--reviewer", REVIEWERS[1], "--commit")

    assert result.returncode == 0, result.stdout + result.stderr
    published = sorted(p.name for p in out.glob("*.jsonl"))
    assert published == ["01_ok.jsonl", "02_ok.jsonl"]
    for name in published:
        row = json.loads((out / name).read_text(encoding="utf-8").strip())
        assert row["annotation_source"] == "human_verified"
        assert row["reviewers"] == list(REVIEWERS)


def test_batch_promote_refuses_to_overwrite_existing_truth(tmp_path):
    """已签发的真值不静默覆盖：没有 --force 就退出 2，原文件不动。"""
    src = tmp_path / "src"
    src.mkdir()
    _write(src / "01_ok.jsonl", _draft("s1"))
    out = tmp_path / "truth"
    out.mkdir()
    existing = _write(out / "01_ok.jsonl", {"sample_id": "旧真值"})

    result = _run(str(BATCH), "--src", str(src), "--out-dir", str(out),
                  "--reviewer", REVIEWERS[0], "--reviewer", REVIEWERS[1], "--commit")

    assert result.returncode == 2, result.stdout
    assert json.loads(existing.read_text(encoding="utf-8").strip())["sample_id"] == "旧真值"


def test_batch_promote_rolls_back_when_publish_hits_a_directory(tmp_path):
    """评审 11-08 复现：目标里预建同名目录，--commit --force 第二份发布抛 WinError 5，
    第一份已落盘。发布阶段也必须整体回滚，正式目录一份新文件都不留。"""
    src = tmp_path / "src"
    src.mkdir()
    _write(src / "01_ok.jsonl", _draft("s1"))
    _write(src / "02_ok.jsonl", _draft("s2"))
    out = tmp_path / "truth"
    (out / "02_ok.jsonl").mkdir(parents=True)

    result = _run(str(BATCH), "--src", str(src), "--out-dir", str(out),
                  "--reviewer", REVIEWERS[0], "--reviewer", REVIEWERS[1],
                  "--commit", "--force")

    assert result.returncode == 1, result.stdout + result.stderr
    assert not (out / "01_ok.jsonl").exists(), "发布中途失败不能留下已签字真值"
    assert (out / "02_ok.jsonl").is_dir(), "原有目录不能被改动"
    assert "已回滚" in result.stderr


def test_batch_promote_restores_overwritten_truth_on_publish_failure(tmp_path):
    """回滚必须把 --force 覆盖掉的旧真值也还原，不只删掉本轮新文件。"""
    src = tmp_path / "src"
    src.mkdir()
    _write(src / "01_ok.jsonl", _draft("s1"))
    _write(src / "02_ok.jsonl", _draft("s2"))
    out = tmp_path / "truth"
    out.mkdir()
    old = _write(out / "01_ok.jsonl", {"sample_id": "发布前的旧真值"})
    (out / "02_ok.jsonl").mkdir()

    result = _run(str(BATCH), "--src", str(src), "--out-dir", str(out),
                  "--reviewer", REVIEWERS[0], "--reviewer", REVIEWERS[1],
                  "--commit", "--force")

    assert result.returncode == 1, result.stdout + result.stderr
    assert json.loads(old.read_text(encoding="utf-8").strip())["sample_id"] == "发布前的旧真值"


def test_scope_file_signs_only_listed_parts(tmp_path):
    """没复核过的图不能被顺手签成真值：--scope-file 之外的文件一律不发布。"""
    src = tmp_path / "src"
    src.mkdir()
    for name, sid in (("01_in_scope.jsonl", "s1"), ("02_other.jsonl", "s2"),
                      ("03_in_scope.jsonl", "s3")):
        _write(src / name, _draft(sid))
    scope = tmp_path / "scope.json"
    scope.write_text(json.dumps(["01_in_scope", "03_in_scope"], ensure_ascii=False),
                     encoding="utf-8")
    out = tmp_path / "truth"

    result = _run(str(BATCH), "--src", str(src), "--out-dir", str(out),
                  "--scope-file", str(scope),
                  "--reviewer", REVIEWERS[0], "--reviewer", REVIEWERS[1], "--commit")

    assert result.returncode == 0, result.stdout + result.stderr
    assert sorted(p.name for p in out.glob("*.jsonl")) == ["01_in_scope.jsonl", "03_in_scope.jsonl"]
    assert "签发范围：2 份" in result.stdout


def test_scope_file_rejects_unknown_part(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    _write(src / "01_ok.jsonl", _draft("s1"))
    scope = tmp_path / "scope.json"
    scope.write_text(json.dumps(["01_ok", "不存在的零件号"], ensure_ascii=False),
                     encoding="utf-8")
    result = _run(str(BATCH), "--src", str(src), "--out-dir", str(tmp_path / "truth"),
                  "--scope-file", str(scope),
                  "--reviewer", REVIEWERS[0], "--reviewer", REVIEWERS[1], "--commit")
    assert result.returncode == 2
    assert "找不到" in result.stdout


def test_scope_file_rejects_ambiguous_part(tmp_path):
    """名单只写 PART 时，PART_A / PART_B 不能一起被签出去（评审 11-08 第三轮）。"""
    src = tmp_path / "src"
    src.mkdir()
    _write(src / "PART_A.jsonl", _draft("s1"))
    _write(src / "PART_B.jsonl", _draft("s2"))
    scope = tmp_path / "scope.json"
    scope.write_text(json.dumps(["PART"], ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "truth"

    result = _run(str(BATCH), "--src", str(src), "--out-dir", str(out),
                  "--scope-file", str(scope),
                  "--reviewer", REVIEWERS[0], "--reviewer", REVIEWERS[1], "--commit")

    assert result.returncode == 2, result.stdout
    assert "匹配到多份" in result.stdout
    assert not out.exists() or list(out.glob("*.jsonl")) == []


def test_scope_file_accepts_explicit_filename_when_names_collide(tmp_path):
    """歧义时写明完整文件名仍然可用，拒绝不是把路堵死。"""
    src = tmp_path / "src"
    src.mkdir()
    _write(src / "PART_A.jsonl", _draft("s1"))
    _write(src / "PART_B.jsonl", _draft("s2"))
    scope = tmp_path / "scope.json"
    scope.write_text(json.dumps(["PART_A.jsonl"], ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "truth"

    result = _run(str(BATCH), "--src", str(src), "--out-dir", str(out),
                  "--scope-file", str(scope),
                  "--reviewer", REVIEWERS[0], "--reviewer", REVIEWERS[1], "--commit")

    assert result.returncode == 0, result.stdout + result.stderr
    assert [p.name for p in out.glob("*.jsonl")] == ["PART_A.jsonl"]


def test_rollback_preserves_backup_when_restore_fails(tmp_path):
    """恢复旧真值被 Windows 拒绝时，不能让 finally 把唯一备份一起删掉。

    评审 11-08 第三轮复现：回滚抛异常后暂存目录被删，旧真值和备份都消失。
    修复后应生成 .promote_recovery_* 并写明恢复路径。
    """
    src = tmp_path / "src"
    src.mkdir()
    _write(src / "01_ok.jsonl", _draft("s1"))
    _write(src / "02_ok.jsonl", _draft("s2"))
    out = tmp_path / "truth"
    out.mkdir()
    _write(out / "01_ok.jsonl", {"sample_id": "发布前的旧真值"})
    (out / "02_ok.jsonl").mkdir()  # 触发发布阶段中途失败

    runner = tmp_path / "runner.py"
    runner.write_text(
        "import os, sys\n"
        f"sys.path.insert(0, {str(BATCH.parent)!r})\n"
        "import promote_batch\n"
        "real = os.replace\n"
        "def fake(a, b):\n"
        "    if str(a).endswith('.bak'):\n"
        "        raise PermissionError('模拟 Windows 恢复旧真值时拒绝访问')\n"
        "    return real(a, b)\n"
        "promote_batch.os.replace = fake\n"
        f"sys.argv = ['promote_batch.py', '--src', {str(src)!r}, '--out-dir', {str(out)!r},\n"
        f"            '--reviewer', {REVIEWERS[0]!r}, '--reviewer', {REVIEWERS[1]!r},\n"
        "            '--commit', '--force']\n"
        "raise SystemExit(promote_batch.main())\n",
        encoding="utf-8")

    result = _run(str(runner))

    assert result.returncode == 1, result.stdout + result.stderr
    assert "备份已保留" in result.stderr
    recovery = list(out.parent.glob(".promote_recovery_*"))
    assert len(recovery) == 1, f"应有且只有一个恢复目录：{recovery}"
    backups = list(recovery[0].glob("*.bak"))
    assert backups, "旧真值备份必须还在"
    manifest = json.loads((recovery[0] / "恢复说明.json").read_text(encoding="utf-8"))
    assert manifest["回滚未完成项"]
    assert any(str(out / "01_ok.jsonl") == d["恢复到"] for d in manifest["备份"])


def test_concurrent_batch_cannot_overwrite_without_force(tmp_path):
    """评审 11-10 第四轮：gate 全过、刚要发布时另一批次写入同名真值，
    本批必须失败并回滚，不能覆盖别人的成果（原子不覆盖写入）。"""
    src = tmp_path / "src"
    src.mkdir()
    _write(src / "01_ok.jsonl", _draft("s1"))
    _write(src / "02_ok.jsonl", _draft("s2"))
    out = tmp_path / "truth"

    runner = tmp_path / "runner.py"
    runner.write_text(
        "import os, sys, json\n"
        f"sys.path.insert(0, {str(BATCH.parent)!r})\n"
        "import promote_batch\n"
        "real_link = os.link\n"
        "def hook(a, b):\n"
        "    if str(b).endswith('01_ok.jsonl') and not getattr(hook, 'done', False):\n"
        "        hook.done = True\n"
        "        other = os.path.join(os.path.dirname(str(b)), '02_ok.jsonl')\n"
        "        with open(other, 'w', encoding='utf-8') as f:\n"
        "            f.write(json.dumps({'sample_id': '另一批次刚写入的真值'}, ensure_ascii=False))\n"
        "    return real_link(a, b)\n"
        "promote_batch.os.link = hook\n"
        f"sys.argv = ['x', '--src', {str(src)!r}, '--out-dir', {str(out)!r},\n"
        f"            '--reviewer', {REVIEWERS[0]!r}, '--reviewer', {REVIEWERS[1]!r}, '--commit']\n"
        "raise SystemExit(promote_batch.main())\n",
        encoding="utf-8")

    result = _run(str(runner))

    assert result.returncode == 1, result.stdout + result.stderr
    assert "未覆盖" in result.stderr
    assert not (out / "01_ok.jsonl").exists(), "本批次已发布的第一份必须回滚删掉"
    other = json.loads((out / "02_ok.jsonl").read_text(encoding="utf-8"))
    assert other["sample_id"] == "另一批次刚写入的真值", "不能覆盖并发批次写入的真值"


def test_force_still_allows_explicit_overwrite(tmp_path):
    """无 --force 走原子不覆盖；显式 --force 仍应能覆盖并升级为 human_verified。"""
    src = tmp_path / "src"
    src.mkdir()
    _write(src / "01_ok.jsonl", _draft("s1"))
    out = tmp_path / "truth"
    out.mkdir()
    _write(out / "01_ok.jsonl", {"sample_id": "上一批真值"})

    result = _run(str(BATCH), "--src", str(src), "--out-dir", str(out),
                  "--reviewer", REVIEWERS[0], "--reviewer", REVIEWERS[1],
                  "--commit", "--force")

    assert result.returncode == 0, result.stdout + result.stderr
    row = json.loads((out / "01_ok.jsonl").read_text(encoding="utf-8").strip())
    assert row["annotation_source"] == "human_verified"
    assert row["reviewers"] == list(REVIEWERS)


def test_force_and_normal_batches_are_mutually_exclusive(tmp_path):
    """评审 11-12 第五轮：A 普通批次发布 01 后，B --force 批次插进来，
    A 遇到 02 冲突回滚时会按路径删掉 B 的 01，最终只剩 02。
    修复后两个批次必须串行，且不能互相删成果。"""
    src_a = tmp_path / "srcA"
    src_b = tmp_path / "srcB"
    src_a.mkdir()
    src_b.mkdir()
    for name, sid in (("01_ok.jsonl", "s1"), ("02_ok.jsonl", "s2")):
        _write(src_a / name, _draft(sid))
        b_row = _draft(sid)
        b_row["engineering_items"][0]["raw_text"] = "B批次-174"
        _write(src_b / name, b_row)
    out = tmp_path / "truth"

    runner = tmp_path / "runner.py"
    runner.write_text(
        "import os, sys, subprocess\n"
        f"sys.path.insert(0, {str(BATCH.parent)!r})\n"
        "import promote_batch\n"
        "real_link = os.link\n"
        "bproc = None\n"
        "def hook(a, b):\n"
        "    global bproc\n"
        "    r = real_link(a, b)\n"
        "    if str(b).endswith('01_ok.jsonl') and bproc is None:\n"
        "        bproc = subprocess.Popen([\n"
        f"            sys.executable, {str(BATCH)!r}, '--src', {str(src_b)!r},\n"
        f"            '--out-dir', {str(out)!r}, '--reviewer', {REVIEWERS[0]!r},\n"
        f"            '--reviewer', {REVIEWERS[1]!r}, '--commit', '--force',\n"
        "            '--lock-timeout', '30'],\n"
        "            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)\n"
        "    return r\n"
        "promote_batch.os.link = hook\n"
        f"sys.argv = ['x', '--src', {str(src_a)!r}, '--out-dir', {str(out)!r},\n"
        f"            '--reviewer', {REVIEWERS[0]!r}, '--reviewer', {REVIEWERS[1]!r}, '--commit']\n"
        "rc = promote_batch.main()\n"
        "if bproc is not None:\n"
        "    bo, be = bproc.communicate(timeout=60)\n"
        "    print('B_RC=' + str(bproc.returncode))\n"
        "print('A_RC=' + str(rc))\n"
        "raise SystemExit(rc)\n",
        encoding="utf-8")

    result = _run(str(runner))

    assert "A_RC=0" in result.stdout, result.stdout + result.stderr
    assert "B_RC=0" in result.stdout, "B 应等到 A 放行后完成签发，而非抢锁失败"
    assert sorted(p.name for p in out.glob("*.jsonl")) == ["01_ok.jsonl", "02_ok.jsonl"], \
        "A 的回滚不能把别的批次签发的 01 删掉"
    row = json.loads((out / "01_ok.jsonl").read_text(encoding="utf-8").strip())
    assert row["engineering_items"][0]["raw_text"] == "B批次-174"


def test_lock_is_released_after_failure(tmp_path):
    """发布失败后锁必须释放，否则后续批次会被永久挡住。

    新实现保留锁文件（文件在≠锁还在），所以断言改成「另一个进程能立刻拿到锁」。
    """
    src = tmp_path / "src"
    src.mkdir()
    _write(src / "01_ok.jsonl", _draft("s1"))
    _write(src / "02_ok.jsonl", _draft("s2"))
    out = tmp_path / "truth"
    out.mkdir()
    (out / "02_ok.jsonl").mkdir()
    first = _run(str(BATCH), "--src", str(src), "--out-dir", str(out),
                 "--reviewer", REVIEWERS[0], "--reviewer", REVIEWERS[1],
                 "--commit", "--force", "--lock-timeout", "5")
    assert first.returncode == 1
    runner = tmp_path / "check_lock.py"
    runner.write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(BATCH.parent)!r})\n"
        "import promote_batch as pb\n"
        f"held = pb._acquire_lock({str(tmp_path / '.truth.promote.lock')!r}, wait=0.2)\n"
        "print('HELD=' + str(held is not None))\n"
        "pb._release_lock(held)\n",
        encoding="utf-8")
    check = _run(str(runner))
    assert "HELD=True" in check.stdout, f"锁未释放：{check.stdout}{check.stderr}"


def _lock_holder(tmp_path, *, backdate: bool = False) -> Path:
    """持锁一段时间并打印就绪标记的独立进程；可顺手把时间戳改到 901 秒前。"""
    holder = tmp_path / "holder.py"
    holder.write_text(
        "import sys, time, re, os, pathlib\n"
        f"sys.path.insert(0, {str(BATCH.parent)!r})\n"
        "import promote_batch as pb\n"
        f"lock = pathlib.Path({str(tmp_path / '.truth.promote.lock')!r})\n"
        "held = pb._acquire_lock(lock, wait=2)\n"
        # Windows 字节锁会挡住另一个句柄读写，所以只通过已持有的 fd 篡改
        + ("os.lseek(held.fd, 0, os.SEEK_SET)\n"
           "s = os.read(held.fd, 4096).decode('utf-8')\n"
           "os.lseek(held.fd, 0, os.SEEK_SET)\n"
           "os.write(held.fd, re.sub(r'at=[\\d.]+', 'at=' + str(time.time()-901), s).encode('utf-8'))\n"
           if backdate else "")
        + "print('HOLDER_READY', flush=True)\n"
          "time.sleep(2.5)\n"
          "pb._release_lock(held)\n",
        encoding="utf-8")
    return holder


def test_live_lock_is_never_revoked_by_backdated_timestamp(tmp_path):
    """评审第六轮：把活锁时间戳调到 901 秒前，第二进程也不许接管。"""
    runner = tmp_path / "runner.py"
    runner.write_text(
        "import subprocess, sys, time\n"
        f"sys.path.insert(0, {str(BATCH.parent)!r})\n"
        "import promote_batch as pb\n"
        f"h = subprocess.Popen([sys.executable, {str(_lock_holder(tmp_path, backdate=True))!r}],\n"
        "                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)\n"
        "assert h.stdout.readline().strip() == 'HOLDER_READY'\n"
        f"held = pb._acquire_lock({str(tmp_path / '.truth.promote.lock')!r}, wait=0.3)\n"
        "print('SECOND=' + str(held is not None))\n"
        "pb._release_lock(held)\n"
        "h.wait(timeout=10)\n",
        encoding="utf-8")
    result = _run(str(runner))
    assert "SECOND=False" in result.stdout, \
        f"活持有者被时间戳接管了：{result.stdout}{result.stderr}"


def test_lock_wait_timeout_is_respected_with_empty_lock_file(tmp_path):
    """评审第六轮 Windows 用例：空锁文件 + 0.3s 超时不得变成死循环。"""
    (tmp_path / ".truth.promote.lock").write_text("", encoding="utf-8")
    runner = tmp_path / "runner.py"
    runner.write_text(
        "import subprocess, sys, time\n"
        f"sys.path.insert(0, {str(BATCH.parent)!r})\n"
        "import promote_batch as pb\n"
        f"h = subprocess.Popen([sys.executable, {str(_lock_holder(tmp_path))!r}],\n"
        "                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)\n"
        "assert h.stdout.readline().strip() == 'HOLDER_READY'\n"
        "t0 = time.monotonic()\n"
        f"held = pb._acquire_lock({str(tmp_path / '.truth.promote.lock')!r}, wait=0.3)\n"
        "print('ELAPSED=%.2f' % (time.monotonic() - t0))\n"
        "print('SECOND=' + str(held is not None))\n"
        "pb._release_lock(held)\n"
        "h.wait(timeout=10)\n",
        encoding="utf-8")
    result = subprocess.run(
        [PYTHON, str(runner)], cwd=str(REPO), capture_output=True, text=True,
        encoding="utf-8", timeout=15)
    assert "SECOND=False" in result.stdout, result.stdout + result.stderr
    elapsed = float(result.stdout.split("ELAPSED=")[1].split()[0])
    assert elapsed < 1.5, f"0.3 秒超时没生效，实际等了 {elapsed}s"


def test_lock_is_auto_released_when_holder_is_killed(tmp_path):
    """持锁进程被 kill 后，系统自动释放；下一批次立刻能拿到，无需等 15 分钟接管。"""
    holder = _lock_holder(tmp_path)
    runner = tmp_path / "runner.py"
    runner.write_text(
        "import subprocess, sys, time\n"
        f"sys.path.insert(0, {str(BATCH.parent)!r})\n"
        "import promote_batch as pb\n"
        f"h = subprocess.Popen([sys.executable, {str(holder)!r}],\n"
        "                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)\n"
        "assert h.stdout.readline().strip() == 'HOLDER_READY'\n"
        "h.kill(); h.wait(timeout=10)\n"
        "t0 = time.monotonic()\n"
        f"held = pb._acquire_lock({str(tmp_path / '.truth.promote.lock')!r}, wait=0.3)\n"
        "print('HELD=' + str(held is not None), 'ELAPSED=%.2f' % (time.monotonic()-t0))\n"
        "pb._release_lock(held)\n",
        encoding="utf-8")
    result = subprocess.run([PYTHON, str(runner)], cwd=str(REPO), capture_output=True,
                            text=True, encoding="utf-8", timeout=15)
    assert "HELD=True" in result.stdout, result.stdout + result.stderr


def test_batch_promote_rejects_placeholder_reviewers(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    _write(src / "01_ok.jsonl", _draft("s1"))
    result = _run(str(BATCH), "--src", str(src), "--out-dir", str(tmp_path / "truth"),
                  "--reviewer", "probe_B", "--reviewer", "复核人甲", "--commit")
    assert result.returncode == 2
    assert "占位符" in result.stdout


def test_signed_truth_verifies_and_packages_deterministically(tmp_path):
    """签发真值目录应保留 10 张原版底图与 LF JSONL，校验与确定性打包可重复。"""
    import shutil
    import zipfile

    pkg_tool = REPO / "data" / "incoming" / "pilot_s76" / "package_signed_truth.py"
    zip1 = tmp_path / "pkg1.zip"
    zip2 = tmp_path / "pkg2.zip"
    r1 = _run(str(pkg_tool), "--verify", "--out", str(zip1), "--json")
    r2 = _run(str(pkg_tool), "--skip-gate", "--out", str(zip2), "--json")
    assert r1.returncode == 0, r1.stdout + r1.stderr
    assert r2.returncode == 0, r2.stdout + r2.stderr
    d1 = json.loads(r1.stdout)
    d2 = json.loads(r2.stdout)
    assert d1["samples"] == 10
    assert d1["items"] == 113
    assert d1["split"] == "dev"
    assert d1["zip_sha256"] == d2["zip_sha256"]
    with zipfile.ZipFile(zip1, "r") as zf:
        names = set(zf.namelist())
    assert len(names) == 22
    assert "SHA256SUMS.txt" in names
    assert "签名记录.json" in names
    assert "img/MGAALU-001001.png" in names

    broken = tmp_path / "truth_copy"
    shutil.copytree(REPO / "data" / "incoming" / "truth", broken)
    (broken / "img" / "MGAALU-001001.png").write_bytes(b"corrupted")
    bad = _run(str(pkg_tool), "--skip-gate", "--truth-dir", str(broken))
    assert bad.returncode != 0
    assert "SHA256" in (bad.stdout + bad.stderr)


def test_workbench_structured_fields_and_box_adjustments_pass_promote_gate(tmp_path):
    """工作台改框导出保留的 quantity/tolerance/depth/thread/fit_code/box_adjustments 应通过签发闸门。"""
    draft = _draft("s_wb_struct")
    draft["engineering_items"] = [
        {
            "type": "thread",
            "raw_text": "9X M3-0.5 TAPPED HOLE ↧7.0",
            "region": "drawing_area",
            "value": 3.0,
            "unit": "mm",
            "quantity": 9,
            "tolerance": {"upper": 0.05, "lower": -0.02},
            "thread": {"standard": "metric", "nominal": 3.0, "pitch": 0.5},
            "fit_code": "H7",
            "depth": 7.0,
            "through": False,
            "box": [0.12, 0.20, 0.36, 0.25],
            "box_precision": "manual",
            "box_adjustments": [
                {"old_box": [0.10, 0.20, 0.35, 0.25], "new_box": [0.12, 0.20, 0.36, 0.25], "by": "复核人甲"}
            ],
        }
    ]
    draft_path = tmp_path / "wb_struct.jsonl"
    _write(draft_path, draft)
    chk = _run(str(TOOL), "check", "--draft", str(draft_path))
    assert chk.returncode == 0, chk.stdout + chk.stderr

    truth_path = tmp_path / "wb_truth.jsonl"
    prom = _run(
        str(TOOL), "promote", "--draft", str(draft_path), "--out", str(truth_path),
        "--reviewer", REVIEWERS[0], "--reviewer", REVIEWERS[1],
    )
    assert prom.returncode == 0, prom.stdout + prom.stderr
    gate = _run(str(TOOL), "gate", "--draft", str(truth_path))
    assert gate.returncode == 0, gate.stdout + gate.stderr

    signed = json.loads(truth_path.read_text(encoding="utf-8").splitlines()[0])
    item = signed["engineering_items"][0]
    assert item["quantity"] == 9
    assert item["tolerance"] == {"upper": 0.05, "lower": -0.02}
    assert item["depth"] == 7.0
    assert item["through"] is False
    assert item["fit_code"] == "H7"
    assert item["thread"]["pitch"] == 0.5
    assert len(item["box_adjustments"]) == 1
