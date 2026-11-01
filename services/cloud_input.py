"""通用文字识别输入限制，来源及本地保守上限见T02记录。"""

def cloud_image_error(width, height, byte_count):
    if min(width, height) < 15 or max(width, height) > 30000:
        return "真实OCR要求图片各边为15至30000像素，请更换图片。"
    if width * height > 160_000_000:
        return "真实OCR要求图片总像素不超过1.6亿，请更换图片。"
    # 不生成Base64副本，按实际编码长度公式检查；本地保守采用十进制10MB。
    if 4 * ((byte_count + 2) // 3) > 10_000_000:
        return "图片Base64编码后超过本地10000000字节上限，请压缩后重传。"
    return None
