"""先检查配置，再通过Waitress启动；检查过程不调用云服务。"""
import argparse
import ipaddress
import sys

from waitress import serve


def configuration_errors(config, host):
    """仅返回配置项名称和规则，不回显凭证或其他配置值。"""
    errors = []
    mode = str(config.get("HUAWEI_MODE", "demo")).strip().lower()
    if mode not in {"demo", "mock", "offline", "local", "sdk", "huawei", "huaweicloud", "cloud"}:
        errors.append("HUAWEI_MODE不在支持范围内。")
    if mode == "local":
        try:
            from services.ocr_model import recognizer
            from services.page_ocr import engine

            engine()
            recognizer()
        except Exception:
            errors.append("本地整页识别无法初始化，请安装 requirements-local.txt 并运行 tools/prepare_local_ocr.py。")
    if mode in {"sdk", "huawei", "huaweicloud", "cloud"}:
        missing = [key for key in ("HUAWEI_AK", "HUAWEI_SK", "HUAWEI_PROJECT_ID", "HUAWEI_REGION")
                   if not str(config.get(key, "") or "").strip()]
        if missing:
            errors.append("云模式缺少配置：" + "、".join(missing))
        if config.get("DRAWMIND_OCR_REFINE"):
            try:
                from services.ocr_model import recognizer
                recognizer()
            except Exception:
                errors.append("局部复识无法初始化，请检查 requirements-ocr.txt 和 tools/prepare_local_ocr.py。")
    limit = config.get("MAX_CONTENT_LENGTH")
    if type(limit) is not int or limit <= 0:
        errors.append("MAX_CONTENT_LENGTH_MB须为正整数。")
    if not ipaddress.ip_address(host).is_loopback:
        secret = config.get("SECRET_KEY", "")
        if not isinstance(secret, str) or len(secret.strip()) < 32 or secret == "dev-only-change-me":
            errors.append("非回环监听须设置至少32字符的独立SECRET_KEY。")
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description="DrawMind配置检查与Waitress启动")
    parser.add_argument("--check", action="store_true", help="仅检查配置，不启动服务或调用云")
    parser.add_argument("--host", default="127.0.0.1", help="监听IP，默认仅本机")
    parser.add_argument("--port", type=int, default=5000, help="监听端口，默认5000")
    args = parser.parse_args(argv)
    try:
        ipaddress.ip_address(args.host)
    except ValueError:
        print("配置检查失败：--host须为有效IP地址。", file=sys.stderr)
        return 2
    if not 1 <= args.port <= 65535:
        print("配置检查失败：--port须为1至65535。", file=sys.stderr)
        return 2
    try:
        from config import Config
    except (ValueError, TypeError):
        print("配置读取失败：请检查环境变量格式，尤其是MAX_CONTENT_LENGTH_MB。", file=sys.stderr)
        return 2
    config = {key: getattr(Config, key) for key in dir(Config) if key.isupper()}
    errors = configuration_errors(config, args.host)
    if errors:
        print("配置检查失败：" + "；".join(errors), file=sys.stderr)
        return 2
    print("配置检查通过；未验证云权限、余额或真实识别效果。")
    if args.check:
        return 0
    from app import app
    app.config["DEBUG"] = False
    print(f"启动Waitress：{args.host}:{args.port}；debug已关闭。", flush=True)
    try:
        serve(app, host=args.host, port=args.port)
    except OSError:
        print("启动失败：请检查监听地址、端口占用及访问权限。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
