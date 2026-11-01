import io
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

os.environ['HUAWEI_MODE'] = 'demo'
sys.stdout.reconfigure(encoding='utf-8')

import requests
from openpyxl import load_workbook
from werkzeug.serving import make_server
from app import app
from services.extractor import build_blocks, extract_structured
from huaweicloudsdkocr.v1 import OcrClient, GeneralTextRequestBody, RecognizeGeneralTextRequest

根目录 = Path(__file__).parent
记录 = {'范围': '独立环境本地HTTP核验，不调用华为云', '检查': [], '规则样例': {}}

with tempfile.TemporaryDirectory(prefix='drawmind-baseline-') as 临时目录:
    app.config.update(UPLOAD_FOLDER=Path(临时目录)/'uploads', OUTPUT_FOLDER=Path(临时目录)/'outputs')
    服务 = make_server('127.0.0.1', 0, app)
    线程 = threading.Thread(target=服务.serve_forever, daemon=True)
    线程.start()
    地址 = f'http://127.0.0.1:{服务.server_port}'
    try:
        首页 = requests.get(地址+'/', timeout=10)
        健康 = requests.get(地址+'/api/health', timeout=10)
        assert 首页.status_code == 健康.status_code == 200
        assert 健康.json()['ocr_mode'] == 'demo'
        记录['检查'].append('首页和健康接口实际HTTP返回200，模式为demo')
        图片 = (根目录/'examples/mechanical_test_drawing.png').read_bytes()
        上传 = requests.post(地址+'/api/recognize', files={'file':('mechanical_test_drawing.png',图片,'image/png')}, timeout=10)
        assert 上传.status_code == 200
        结果 = 上传.json()
        assert 结果['provider'] == 'demo'
        保存文件 = app.config['OUTPUT_FOLDER']/(结果['job_id']+'.json')
        assert 保存文件.exists()
        assert json.loads(保存文件.read_text(encoding='utf-8')) == 结果
        记录['检查'].append('合法示例上传、Demo结果和JSON保存通过；识别结果来自内置文本')
        导出 = requests.get(地址+'/api/export/'+结果['job_id'],timeout=10)
        assert 导出.status_code == 200
        工作簿 = load_workbook(io.BytesIO(导出.content))
        assert 工作簿.sheetnames[:3] == ['结构化结果','字段明细','OCR原文']
        assert {'任务信息','字段复核','校核问题','OCR证据','工程条目','复核记录','人工区域'} <= set(工作簿.sheetnames)
        assert 工作簿['结构化结果']['B2'].value == 结果['result']['title']
        记录['检查'].append('实际Excel下载可打开，十张工作表存在，标题与当前结果一致')
        伪图片 = requests.post(地址+'/api/recognize', files={'file':('fake.png',b'not an image','image/png')},timeout=10)
        assert 伪图片.status_code == 400
        记录['检查'].append('非图片内容伪装为png返回400，在调用OCR前被拒绝')
        app.config.update(HUAWEI_MODE='sdk', HUAWEI_AK='', HUAWEI_SK='', HUAWEI_PROJECT_ID='')
        失败 = requests.post(地址+'/api/recognize',files={'file':('test.png',图片,'image/png')},timeout=10)
        assert 失败.status_code == 502
        assert 失败.json()['error_code'] == 'RECOGNITION_FAILED'
        assert 失败.json()['status'] == 'failed'
        assert 'result' not in 失败.json()
        失败记录 = app.config['OUTPUT_FOLDER']/(失败.json()['job_id']+'.json')
        assert json.loads(失败记录.read_text(encoding='utf-8'))['stage'] == '初始化'
        失败导出 = requests.get(地址+'/api/export/'+失败.json()['job_id'],timeout=10)
        assert 失败导出.status_code == 409
        记录['检查'].append('SDK缺少配置返回502且不回退Demo；失败记录已保存，禁止导出Excel')
    finally:
        服务.shutdown()
        服务.server_close()
        线程.join(timeout=5)
        app.config['HUAWEI_MODE'] = 'demo'

for 名称, 文本 in {
    '材料消歧': ['材料：SUS304'],
    '工程表达': ['4-Φ10','Φ50 +0.02/-0.01','Ra3.2','M8x1.25-6H'],
}.items():
    结果 = extract_structured(build_blocks(文本),'baseline.png')
    记录['规则样例'][名称] = {键:结果[键] for 键 in ['title','part_numbers','dimensions','materials']}
记录['SDK'] = '华为OCR请求、客户端及请求体类导入通过，未发起真实请求'
输出目录 = 根目录/'核验记录'
输出目录.mkdir(exist_ok=True)
(输出目录/'基线结果.json').write_text(json.dumps(记录,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(记录,ensure_ascii=False,indent=2))
