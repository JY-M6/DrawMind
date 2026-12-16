from __future__ import annotations

import base64
import json
import math
from dataclasses import asdict, dataclass
from typing import Any, Mapping

DEMO_DRAWING_TEXT = """\
零件号：JX-2024-001
图纸名称：传动轴组件
材料：45钢
尺寸：Ø32×120，M8×1.25，R5，120±0.05 mm
数量：2
表面处理：发黑
技术要求
1. 未注圆角R2。
2. 未注公差按GB/T 1804-m执行。
3. 安装前去除毛刺。
备注：装配时注意方向标记。
DWG-2024-001-A
"""


@dataclass
class OCRBlock:
    text: str
    left: float = 0.0
    top: float = 0.0
    width: float = 0.0
    height: float = 0.0
    confidence: float | None = None
    block_id: str = ""
    text_raw: str = ""
    polygon: list[dict[str, float]] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class OCRProvider:
    name = "unknown"

    def recognize(
        self,
        image_bytes: bytes,
        filename: str = "",
        demo_text: str = "",
    ) -> list[OCRBlock]:
        raise NotImplementedError


class DemoOCRProvider(OCRProvider):
    """无需云凭证的演示提供方，便于先验证前后端和规则引擎。"""

    name = "demo"

    def recognize(
        self,
        image_bytes: bytes,
        filename: str = "",
        demo_text: str = "",
    ) -> list[OCRBlock]:
        text = (demo_text or DEMO_DRAWING_TEXT).strip()
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        blocks: list[OCRBlock] = []
        for index, line in enumerate(lines):
            blocks.append(
                OCRBlock(
                    text=line,
                    left=12.0,
                    top=float(index * 24),
                    width=float(max(80, len(line) * 14)),
                    height=20.0,
                    confidence=1.0,
                    block_id=f"b{index + 1:03d}",
                    text_raw=line,
                )
            )
        return blocks


class HuaweiOCRProvider(OCRProvider):
    """华为云通用文字识别适配器。

    使用华为云 Python SDK + AK/SK。不同区域的 OCR 产品名和 API
    版本可能不同，具体以控制台“API参考”页面为准。
    """

    name = "huaweicloud-ocr"

    def __init__(
        self,
        ak: str,
        sk: str,
        project_id: str,
        region: str = "cn-north-4",
        endpoint: str = "",
    ) -> None:
        missing = [
            key
            for key, value in {
                "HUAWEI_AK": ak,
                "HUAWEI_SK": sk,
                "HUAWEI_PROJECT_ID": project_id,
            }.items()
            if not value
        ]
        if missing:
            raise RuntimeError("缺少华为云配置：" + "、".join(missing))

        self._client = self._build_client(ak, sk, project_id, region, endpoint)

    @staticmethod
    def _build_client(
        ak: str,
        sk: str,
        project_id: str,
        region: str,
        endpoint: str,
    ) -> Any:
        try:
            from huaweicloudsdkcore.auth.credentials import BasicCredentials
            from huaweicloudsdkocr.v1 import GeneralTextRequestBody
            from huaweicloudsdkocr.v1 import OcrClient
            from huaweicloudsdkocr.v1 import RecognizeGeneralTextRequest
        except ImportError as exc:
            raise RuntimeError(
                "未安装华为云 OCR SDK，请执行："
                "pip install huaweicloudsdkcore huaweicloudsdkocr"
            ) from exc

        credentials = BasicCredentials(ak, sk, project_id)
        builder = OcrClient.new_builder().with_credentials(credentials)

        if endpoint:
            builder = builder.with_endpoint(endpoint)
        else:
            try:
                from huaweicloudsdkocr.v1.region.ocr_region import OcrRegion

                builder = builder.with_region(OcrRegion.value_of(region))
            except ImportError:
                from huaweicloudsdkcore.region.region import Region

                builder = builder.with_region(Region.value_of(region))

        return builder.build()

    def recognize(
        self,
        image_bytes: bytes,
        filename: str = "",
        demo_text: str = "",
    ) -> list[OCRBlock]:
        try:
            from huaweicloudsdkocr.v1 import GeneralTextRequestBody
            from huaweicloudsdkocr.v1 import RecognizeGeneralTextRequest
        except ImportError as exc:
            raise RuntimeError("华为云 OCR SDK 导入失败") from exc

        image_base64 = base64.b64encode(image_bytes).decode("ascii")
        request = RecognizeGeneralTextRequest()
        # 显式关闭方向校正：开启后云端会旋转图片，返回的坐标属于旋转后的坐标系，
        # 与原图宽高不是同一空间，后续的区域先验与证据框会整体错位。
        # 当前产品不做自动旋转，因此固定传 false。
        request.body = GeneralTextRequestBody(image=image_base64, detect_direction=False)

        try:
            response = self._client.recognize_general_text(request)
        except Exception as exc:
            raise RuntimeError(f"华为云 OCR 调用失败：{exc}") from exc

        payload = _to_plain_value(response)
        self.raw_response = payload
        error = _response_error(payload)
        if error:
            # 云端明确报了错（400 时 body 是 {"error_code","error_msg"}，不在 result 里）。
            # 直接报云端原因，别让使用者去查「返回结构」这种误导性说法。
            raise RuntimeError(
                f"华为云 OCR 调用被拒绝：{error['code']} {error['message']}".strip()
            )
        direction = _response_direction(payload)
        if direction is None:
            # 拿不到方向信息就无法确认坐标还在原图坐标系里。
            # 服务端做了倾斜校正时坐标会静默错位，而越界校验未必能发现。
            # 宁可失败也不要错证据——这里必须 fail-closed。
            raise RuntimeError(
                "华为云 OCR 响应里没有可用的 direction 字段，无法确认坐标是否仍在原图坐标系，"
                "已拒绝使用。请检查接口版本与返回结构。"
            )
        if direction != DIRECTION_UNCORRECTED:
            # 服务端做了倾斜校正，坐标已不在原图坐标系里。继续用会让证据框与原图错位，
            # 而越界校验未必能发现（旋转后的图尺寸接近原图）。宁可失败也不要错证据。
            raise RuntimeError(
                f"华为云 OCR 返回了方向校正后的坐标（direction={direction}），"
                "与原图坐标系不一致，已拒绝使用。请确认请求未开启 detect_direction。"
            )
        blocks = _parse_ocr_payload(payload)
        if not blocks:
            raise RuntimeError(
                "华为云 OCR 已返回，但未解析到 words_result / words_block_list。"
                "请检查服务区域、接口版本和返回结构。"
            )
        return blocks


DIRECTION_UNCORRECTED = -1.0


def _response_error(payload: Any) -> dict[str, str] | None:
    """识别云端返回的错误体（400 时是 {"error_code","error_msg"}，不在 result 里）。"""

    if not isinstance(payload, Mapping):
        return None
    code = payload.get("error_code")
    message = payload.get("error_msg")
    if code is None and message is None:
        return None
    return {"code": str(code or ""), "message": str(message or "")}


def _response_direction(payload: Any) -> float | None:
    """取响应里的 direction（图片朝向）。

    未开启方向校正时服务端返回 -1；开启后返回逆时针旋转角度（0~359）。
    返回 None 表示响应里没有可用的方向信息（字段缺失、值为 null 或不是数值），
    调用方必须据此拒绝——方向未知时无法确认坐标还在原图坐标系里。
    """

    if not isinstance(payload, Mapping):
        return None
    result = payload.get("result")
    if not isinstance(result, Mapping):
        return None
    direction = result.get("direction")
    if direction is None:
        return None
    try:
        value = float(direction)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _to_plain_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {key: _to_plain_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_plain_value(item) for item in value]

    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        try:
            return _to_plain_value(to_dict())
        except Exception:
            pass

    to_json = getattr(value, "to_json", None)
    if callable(to_json):
        try:
            raw = to_json()
            return json.loads(raw) if isinstance(raw, str) else _to_plain_value(raw)
        except Exception:
            pass

    return str(value)


def _find_words_results(value: Any) -> list[dict[str, Any]]:
    result_keys = ("words_result", "words_block_list")
    if isinstance(value, dict):
        for key in result_keys:
            direct = value.get(key)
            if isinstance(direct, list):
                return [item for item in direct if isinstance(item, dict)]

        result = value.get("result")
        if isinstance(result, dict):
            for key in result_keys:
                nested = result.get(key)
                if isinstance(nested, list):
                    return [item for item in nested if isinstance(item, dict)]

        for item in value.values():
            found = _find_words_results(item)
            if found:
                return found
    elif isinstance(value, list):
        for item in value:
            found = _find_words_results(item)
            if found:
                return found
    return []


def _as_confidence(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, Mapping):
        # 旧接口把置信度包在 {"confidence": 0.99, "words": [...]} 里。
        value = value.get("confidence")
        if value is None:
            return None
    if isinstance(value, (list, tuple)):
        if not value:
            return None
        value = value[0]
    try:
        number = float(value)
        return number if math.isfinite(number) and 0 <= number <= 1 else None
    except (TypeError, ValueError):
        return None


def _location_box(location: Any) -> tuple[float, float, float, float]:
    # 只兼容明确的矩形输入；四点必须由四点校验器通过后再计算外接矩形。
    try:
        if isinstance(location, dict):
            box = tuple(float(value) for value in (
                location.get("left", location.get("x", 0)),
                location.get("top", location.get("y", 0)),
                location.get("width", 0), location.get("height", 0),
            ))
            if all(math.isfinite(value) for value in box) and box[2] > 0 and box[3] > 0:
                return box
        elif (isinstance(location, (list, tuple)) and len(location) == 4
              and all(isinstance(item, (int, float)) for item in location)):
            x1, y1, x2, y2 = (float(item) for item in location)
            if all(math.isfinite(value) for value in (x1, y1, x2, y2)):
                return min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1)
    except (TypeError, ValueError):
        pass
    return 0.0, 0.0, 0.0, 0.0

def _is_quad_location(location: Any) -> bool:
    """区分四点输入与矩形输入。

    `[x1, y1, x2, y2]` 是合法的矩形写法，不是四点；只有点列表/点字典才按四点校验。
    四点输入一旦被判非法，矩形也必须清零，否则前端会用矩形补框，把无效四点显示成有效证据。
    """

    if not isinstance(location, (list, tuple)) or len(location) < 4:
        return False
    if all(isinstance(item, (int, float)) for item in location[:4]):
        return False
    return any(
        isinstance(item, dict)
        or (isinstance(item, (list, tuple)) and len(item) >= 2)
        for item in location[:4]
    )


def _location_polygon(location: Any) -> list[dict[str, float]] | None:
    """保留真实四点；缺失或退化坐标不伪造为有效证据。"""
    if not isinstance(location, (list, tuple)) or len(location) != 4:
        return None
    try:
        points = [(float(p["x"]), float(p["y"])) if isinstance(p, dict)
                  else (float(p[0]), float(p[1])) for p in location]
    except (TypeError, ValueError, KeyError, IndexError):
        return None
    if len(set(points)) != 4 or any(not math.isfinite(v) for p in points for v in p):
        return None
    cx = sum(p[0] for p in points) / 4
    cy = sum(p[1] for p in points) / 4
    points.sort(key=lambda p: math.atan2(p[1] - cy, p[0] - cx))
    crosses = []
    for i in range(4):
        a, b, c = points[i], points[(i + 1) % 4], points[(i + 2) % 4]
        crosses.append((b[0]-a[0])*(c[1]-b[1]) - (b[1]-a[1])*(c[0]-b[0]))
    if not all(v > 0 for v in crosses):
        return None
    start = min(range(4), key=lambda i: (points[i][1], points[i][0]))
    points = points[start:] + points[:start]
    return [{"x": x, "y": y} for x, y in points]


def _parse_ocr_payload(payload: Any) -> list[OCRBlock]:
    blocks: list[OCRBlock] = []
    for index, item in enumerate(_find_words_results(payload)):
        text = str(item.get("words") or item.get("text") or "").strip()
        if not text:
            continue

        location = item.get("location")
        polygon = _location_polygon(location)
        if _is_quad_location(location) and polygon is None:
            # 四点输入但被判非法（重复/共线/非有限）：矩形一并清零，
            # 禁止前端回退成有效证据。
            left = top = width = height = 0.0
        else:
            left, top, width, height = _location_box(location)
            if polygon:
                xs, ys = [p["x"] for p in polygon], [p["y"] for p in polygon]
                left, top, width, height = min(xs), min(ys), max(xs)-min(xs), max(ys)-min(ys)
        blocks.append(
            OCRBlock(
                text=text,
                left=left,
                top=top,
                width=width,
                height=height,
                confidence=_as_confidence(item.get("confidence")),
                block_id=f"b{index + 1:03d}",
                text_raw=str(item.get("words") or item.get("text") or ""),
                polygon=polygon,
            )
        )
    return blocks


def build_ocr_provider(config: Mapping[str, Any]) -> OCRProvider:
    mode = str(config.get("HUAWEI_MODE", "demo")).strip().lower()
    if mode == "local":
        from services.page_ocr import LocalPageOCRProvider

        return LocalPageOCRProvider(scan_review=config.get("DRAWMIND_OCR_PROFILE") == "scan")
    if mode in {"demo", "mock", "offline"}:
        return DemoOCRProvider()
    if mode in {"sdk", "huawei", "huaweicloud", "cloud"}:
        return HuaweiOCRProvider(
            ak=str(config.get("HUAWEI_AK", "")),
            sk=str(config.get("HUAWEI_SK", "")),
            project_id=str(config.get("HUAWEI_PROJECT_ID", "")),
            region=str(config.get("HUAWEI_REGION", "cn-north-4")),
            endpoint=str(config.get("HUAWEI_OCR_ENDPOINT", "")),
        )
    raise RuntimeError(f"不支持的 HUAWEI_MODE：{mode}")




