"""开发集回放必须显式一一对位，既有结果与方向未知的框不能冒充新预测。"""

import json

import pytest
from PIL import Image

from tools.replay_local_ocr import read_map, replay


@pytest.mark.parametrize(
    "bad",
    [
        "a",
        "a=a",
        "0" * 32 + "=a",
        "0" * 32 + "=a," + "1" * 32 + "=a",
        "0" * 32 + "=a," + "0" * 32 + "=b",
        "0" * 32 + "=a," + "1" * 32 + "=c",
    ],
)
def test_map_rejects_bad_or_incomplete_assignments(tmp_path, bad):
    path = tmp_path / "map.txt"
    path.write_text(bad, encoding="utf-8")
    with pytest.raises(ValueError):
        read_map(path, {"a", "b"})


def test_replay_never_claims_live_and_never_uses_rotated_boxes(tmp_path):
    image = tmp_path / "a.png"
    Image.new("L", (320, 240), 255).save(image)
    source = {
        "result": {
            "direction": -1,
            "words_block_list": [
                {"words": "Ø42", "location": [[35, 45], [85, 45], [85, 68], [35, 68]]},
                {"words": "78", "location": [[-1, 55], [85, 55], [85, 72], [-1, 72]]},
            ],
        }
    }
    output = replay(json.dumps(source), image, "rules")
    assert output["task"]["mode"] == "replay"
    assert output["result"]["dimensions"] == ["Ø42"]
    assert output["blocks"][1]["polygon"] is None and output["blocks"][1]["width"] == 0
    for direction in (0, 90, None):
        source["result"]["direction"] = direction
        with pytest.raises(ValueError):
            replay(json.dumps(source), image, "rules")
