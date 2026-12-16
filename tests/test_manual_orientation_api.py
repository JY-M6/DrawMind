from hashlib import sha256
from io import BytesIO
import sys
from types import ModuleType

from PIL import Image

import app as web
from services.ocr_provider import OCRBlock


def fixture_png():
    b = BytesIO()
    with Image.new("RGB", (600, 400), "white") as img:
        img.putpixel((10, 10), (0, 0, 0))
        img.save(b, "PNG")
    return b.getvalue()


def ob(key, text, x, y, w, h):
    return OCRBlock(text, x, y, w, h, 0.99, key, text,
                    [{"x": a, "y": b} for a, b in ((x,y), (x+w,y), (x+w,y+h), (x,y+h))])


def configured(monkeypatch, tmp_path, mode):
    for k,v in {"TESTING": True, "HUAWEI_MODE": mode,
                "UPLOAD_FOLDER": tmp_path/"uploads", "OUTPUT_FOLDER": tmp_path/"outputs"}.items():
        monkeypatch.setitem(web.app.config,k,v)
    return web.app.test_client()


def test_rotated_recognition_keeps_original_hash_frames_and_distinct_dimensions(monkeypatch, tmp_path):
    client = configured(monkeypatch,tmp_path,"local")
    observed = []
    class Fixed:
        name = "rapidocr-ppocrv4"
        def recognize(self, *, image_bytes, **_):
            with Image.open(BytesIO(image_bytes)) as img:
                observed.append(img.size)
                assert img.getpixel((389,10)) == (0,0,0)
            self.raw_response = {"provider":self.name, "lines":[]}
            return [ob("a","Ø13 mm",50,110,70,20), ob("b","Ø13 mm",240,400,70,20),
                    ob("bad","Ø21 mm",401,140,30,14)]
    class Review:
        active=False
        def __init__(self, *_a, **_kw):
            pass
    mock_refine = ModuleType("services.local_ocr")
    mock_refine.LocalReview = Review
    monkeypatch.setitem(sys.modules, "services.local_ocr", mock_refine)
    monkeypatch.setattr("services.ocr_model.recognizer", lambda:None)
    monkeypatch.setattr(web,"build_ocr_provider",lambda _:Fixed())
    extract = web.extract_structured
    monkeypatch.setattr(web,"extract_structured",lambda *a, **kw: extract(*a, **{**kw, "local_review":None}))
    original=fixture_png()
    response=client.post("/api/recognize",data={"file":(BytesIO(original),"orientation.png"),"ocr_rotate_clockwise":"90"})
    assert response.status_code==200,response.get_data(as_text=True)
    data=response.get_json()
    assert observed==[(400,600)]
    assert (data["task"]["image_width"],data["task"]["image_height"])==(600,400)
    assert data["task"]["source_image_sha256"]==sha256(original).hexdigest()
    assert next((tmp_path/"uploads").iterdir()).read_bytes()==original
    blocks={b["block_id"]:b for b in data["blocks"]}
    assert blocks["a"]["polygon"][0]=={"x":110.,"y":350.}
    assert blocks["b"]["polygon"][0]=={"x":400.,"y":160.}
    assert blocks["bad"]["polygon"] is None and blocks["bad"]["width"]==0
    assert data["result"]["ocr_orientation"]["missing_geometry_count"]==1
    assert data["result"]["region_meta"]["image_width"]==600
    assert [it["source_block_ids"] for it in data["engineering_items"] if it["value"]==13]==[["a"],["b"]]
    assert not data["confirmed_engineering_items"]


def test_invalid_or_nonlocal_orientation_does_not_upload(monkeypatch,tmp_path):
    client=configured(monkeypatch,tmp_path,"demo")
    for degrees,code in [("45","OCR_ROTATION_INVALID"),("90","OCR_ROTATION_LOCAL_ONLY")]:
        response=client.post("/api/recognize",data={"file":(BytesIO(fixture_png()),"rotation.png"),"ocr_rotate_clockwise":degrees})
        assert (response.status_code,response.get_json()["error_code"])==(400,code)
    assert not (tmp_path/"uploads").exists()
