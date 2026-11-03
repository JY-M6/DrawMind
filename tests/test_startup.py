"""验证启动配置、错误去敏和Waitress入口，不调用真实云。"""
import os
import subprocess
import sys
import socket
import time
from urllib.request import urlopen
from urllib.error import URLError
from types import SimpleNamespace

import pytest

import serve


def config(**changes):
    result = {"HUAWEI_MODE": "demo", "MAX_CONTENT_LENGTH": 12 * 1024 * 1024,
              "SECRET_KEY": "dev-only-change-me"}
    result.update(changes)
    return result


@pytest.mark.parametrize("mode", ["demo", "mock", "offline"])
def test_local_demo_does_not_require_cloud_keys(mode):
    assert serve.configuration_errors(config(HUAWEI_MODE=mode), "127.0.0.1") == []


@pytest.mark.parametrize("mode", ["sdk", "huawei", "huaweicloud", "cloud", " SDK "])
def test_cloud_aliases_require_configuration_without_echoing_values(mode):
    errors = serve.configuration_errors(config(HUAWEI_MODE=mode, HUAWEI_AK="秘密值"), "127.0.0.1")
    assert len(errors) == 1 and "HUAWEI_SK" in errors[0] and "HUAWEI_PROJECT_ID" in errors[0]
    assert "秘密值" not in errors[0]
    assert serve.configuration_errors(config(HUAWEI_MODE=mode, HUAWEI_AK="a", HUAWEI_SK="b",
                                             HUAWEI_PROJECT_ID="p", HUAWEI_REGION="cn-north-4"), "127.0.0.1") == []


def test_unknown_mode_limit_and_non_loopback_secret():
    assert "HUAWEI_MODE" in serve.configuration_errors(config(HUAWEI_MODE="秘密值"), "127.0.0.1")[0]
    for limit in (0, -1, "12", None, True):
        assert serve.configuration_errors(config(MAX_CONTENT_LENGTH=limit), "127.0.0.1")
    assert serve.configuration_errors(config(), "0.0.0.0")
    assert serve.configuration_errors(config(SECRET_KEY="x" * 32), "0.0.0.0") == []


def test_main_checks_without_importing_app_and_starts_without_debug(monkeypatch):
    fake_config = SimpleNamespace(**config())
    monkeypatch.setitem(sys.modules, "config", SimpleNamespace(Config=fake_config))
    fake_app = SimpleNamespace(config={"DEBUG": True})
    monkeypatch.setitem(sys.modules, "app", SimpleNamespace(app=fake_app))
    calls = []
    monkeypatch.setattr(serve, "serve", lambda app, **kwargs: calls.append((app, kwargs)))
    assert serve.main(["--check"]) == 0 and not calls
    assert fake_app.config["DEBUG"] is True
    assert serve.main(["--port", "5001"]) == 0
    assert fake_app.config["DEBUG"] is False
    assert calls == [(fake_app, {"host": "127.0.0.1", "port": 5001})]


@pytest.mark.parametrize("args", [["--port", "0"], ["--port", "65536"], ["--host", "不是IP"]])
def test_bad_listener_rejected_before_server(args, monkeypatch):
    monkeypatch.setattr(serve, "serve", lambda *a, **kw: pytest.fail("非法监听参数不应启动"))
    assert serve.main(args) == 2


@pytest.mark.parametrize("changes,expected", [
    ({}, 0), ({"HUAWEI_MODE": "sdk"}, 2),
    ({"HUAWEI_MODE": "PRIVATE_SENTINEL"}, 2),
    ({"MAX_CONTENT_LENGTH_MB": "PRIVATE_SENTINEL"}, 2),
    ({"MAX_CONTENT_LENGTH_MB": "0"}, 2),
])
def test_cli_exit_status_and_no_secret_output(changes, expected):
    env = dict(os.environ, PYTHONUTF8="1", HUAWEI_MODE="demo", HUAWEI_AK="PRIVATE_SENTINEL",
               HUAWEI_SK="", HUAWEI_PROJECT_ID="", HUAWEI_REGION="cn-north-4", MAX_CONTENT_LENGTH_MB="12")
    env.update(changes)
    completed = subprocess.run([sys.executable, "serve.py", "--check"], env=env,
                               capture_output=True, text=True, encoding="utf-8", timeout=15)
    assert completed.returncode == expected
    assert "PRIVATE_SENTINEL" not in completed.stdout + completed.stderr
    assert "Traceback" not in completed.stdout + completed.stderr


def test_real_waitress_process_health_and_shutdown(tmp_path):
    # 独立子进程仅监听回环地址；不上传图、不调用OCR。
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    env = dict(os.environ, PYTHONUTF8="1", HUAWEI_MODE="demo", HUAWEI_AK="", HUAWEI_SK="",
               HUAWEI_PROJECT_ID="", MAX_CONTENT_LENGTH_MB="12")
    with (tmp_path / "startup.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen([sys.executable, "serve.py", "--port", str(port)],
                                   env=env, stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                assert process.poll() is None, "启动进程提前退出"
                try:
                    with urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1) as response:
                        assert response.status == 200
                    break
                except URLError:
                    time.sleep(0.05)
            else:
                pytest.fail("Waitress未在15秒内响应健康检查")
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
    assert "debug已关闭" in (tmp_path / "startup.log").read_text(encoding="utf-8")
