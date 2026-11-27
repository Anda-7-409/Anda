"""基于已保存的模型原始输出重新评分，不调用 API。"""

import json
from pathlib import Path

from run_live_test import expected_map, score_output

OUT = Path(__file__).resolve().parent
RAW = OUT / "live_raw_outputs.json"
RESULTS = OUT / "live_results.json"


def main():
    raw = json.loads(RAW.read_text(encoding="utf-8"))
    expected, weekdays = expected_map()
    results = []
    for key, response in raw.items():
        model, prompt_key = key.split("::", 1)
        item = {
            "model": model,
            "prompt": prompt_key,
            "http_ok": response.get("ok"),
            "http_status": response.get("status"),
            "elapsed": response.get("elapsed"),
            "usage": response.get("usage", {}),
        }
        if response.get("ok"):
            item.update(score_output(response.get("content", ""), prompt_key, expected, weekdays))
        else:
            item["error"] = response.get("error", "")
        results.append(item)
        print(model, prompt_key, "eval=", item.get("evaluation_ok"),
              "acc=", item.get("cell_accuracy"), "reason=", item.get("evaluation_reason"))
    RESULTS.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print("rescored:", RESULTS)


if __name__ == "__main__":
    main()
