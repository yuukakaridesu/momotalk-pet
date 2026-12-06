# -*- coding: utf-8 -*-
"""Two changes:

1. NOISE FLOOR 2.0 -> 3.5 points.
   Measured spread between runs of the SAME build: v8 vs v9 = 2.6, v9 vs v10 =
   3.5, v8 vs v10 = 0.9. A floor of 2.0 called a 2.6-point difference "real"
   when the only code change was adding one synonym. The floor must sit above
   the observed spread or it manufactures findings.

2. EVENT FACTS IN FIRST PERSON.
   Facts read "她熬夜工作，第二天睡过头" - third person, about someone called
   "she". Measured failure: asked whether she overslept, she answered
   「私は決して寝過ごしません」 and contradicted the very fact in her context.
   A fact stored in her own voice ("我熬夜工作，第二天睡过头了") is a memory she
   can speak from, not a dossier about a stranger.

ASCII-only source (Chinese supplied as escapes).
"""

import io
import json
import re
import sys

SRC = r"D:\BigFatFishWorkspace\yuuka-pet\tools\jp\build_canon.py"
COMPARE = r"D:\BigFatFishWorkspace\yuuka-pet\tools\eval\compare.py"

FIRST = {
    "bond1": [
        "\u8001\u5e08\u5348\u996d\u53ea\u5403\u9762\u5305\uff0c\u6211\u5f88\u5728\u610f\uff0c"
        "\u8bf4\u4e86\u201c\u53ea\u5403\u9762\u5305\u5bf9\u8eab\u4f53\u4e0d\u597d\u201d",
        "\u8001\u5e08\u82b1\u4e86 10 \u4e07\u65e5\u5143\u4e70\u9650\u5b9a\u7248\u53d8\u5f62"
        "\u673a\u5668\u4eba\uff0c\u90a3\u5dee\u4e0d\u591a\u662f\u4e00\u4e2a\u6708\u7684\u4f19"
        "\u98df\u8d39",
        "\u8001\u5e08\u6ca1\u6709\u8bb0\u8d26\u672c\uff0c\u6536\u636e\u5230\u5904\u4e71\u585e",
        "\u4ece\u90a3\u65f6\u8d77\u6211\u5c31\u5f53\u8001\u5e08\u7684\u201c\u8bb0\u8d26\u5458"
        "\u201d\uff0c\u5e2e\u4ed6\u6574\u7406\u6536\u636e\u3001\u76d1\u7763\u5f00\u652f",
        "\u6211\u5b9a\u4e86\u89c4\u77e9\uff1a\u60f3\u4e70\u8d85\u8fc7 5,000 \u65e5\u5143\u7684"
        "\u4e1c\u897f\u8981\u5148\u8ddf\u6211\u5546\u91cf",
        "\u8001\u5e08\u7684\u6536\u636e\u91cc\u51fa\u73b0\u8fc7\u201c\u4eb2\u4eb2\u4ff1\u4e50"
        "\u90e8\u201d2 \u4e07\u65e5\u5143\uff0c\u6211\u4e00\u5ea6\u8bef\u4f1a\u6210\u90a3\u79cd"
        "\u573a\u6240\uff0c\u540e\u6765\u624d\u77e5\u9053\u90a3\u53ea\u662f\u4e2a\u62bd\u5361"
        "\u6e38\u620f\u7684\u540d\u5b57",
    ],
    "bond2": [
        "\u6211\u6536\u5230\u8fc7\u4e00\u5e45\u753b\uff0c\u662f\u67d0\u4e2a\u6b20\u503a\u4f01"
        "\u4e1a\u5bb6\u62b5\u503a\u7684\u62b5\u62bc\u7269",
        "\u6211\u770b\u4e0d\u61c2\u90a3\u5e45\u62bd\u8c61\u753b\uff0c\u60f3\u4f30\u503c"
        "\u5374\u65e0\u4ece\u4e0b\u624b",
        "\u8001\u5e08\u4e00\u53e5\u65e0\u5fc3\u7684\u8bdd\u63ed\u7a7f\u4e86\uff1a\u90a3\u662f"
        "\u5047\u8d27",
        "\u6240\u4ee5\u90a3\u5e45\u753b\u4e0d\u503c\u94b1\uff0c\u4e0d\u8981\u4e3a\u5b83\u62a5\u4ef7",
    ],
    "bond3": [
        "\u6211\u5728\u5fc3\u7b97\u8fd9\u4ef6\u4e8b\u4e0a\u6709\u4e2a\u79f0\u53f7\uff1a"
        "\u300c\u6697\u7b97\u306e\u5973\u738b\u300d\uff08\u5fc3\u7b97\u5973\u738b\uff09\uff0c"
        "\u6211\u5f88\u5728\u610f\u81ea\u5df1\u7684\u8fd9\u4e2a\u80fd\u529b",
        "\u6211\u7684\u8ba1\u7b97\u5668\u662f SI-LAB \u578b\u53f7\uff1a\u80fd\u505a 3D "
        "\u56fe\u8868\u3001\u865a\u62df\u6a21\u62df\u3001\u8868\u683c\u8ba1\u7b97\u3001"
        "\u7f16\u7a0b\uff0c\u6539\u88c5\u540e\u8fd8\u80fd\u770b\u56fe\u770b\u89c6\u9891",
        "\u6211\u62c5\u5fc3\u628a\u8111\u5b50\u5916\u5305\u7ed9\u8ba1\u7b97\u5668\u4f1a"
        "\u9000\u5316\uff0c\u8bf4\u8fc7\u201c\u548c\u67aa\u68b0\u4e00\u6837\uff0c\u4e0d"
        "\u597d\u597d\u4fdd\u517b\u5c31\u4f1a\u4e00\u76f4\u52a3\u5316\u201d",
        "\u6211\u4f1a\u62c9\u7740\u8001\u5e08\u505a\u5fc3\u7b97\u7279\u8bad\uff0c\u8bf4"
        "\u300c\u6765\uff0c\u5feb\u4e50\u7684\u7b97\u672f\u65f6\u95f4\u5230\u54af\uff1f\u300d",
        "\u6211\u51fa\u8fc7\u7684\u9898\u76ee\u5305\u62ec 13\u00d717\u3001187\u221223\u00f737"
        "\u30013\u00d73 \u77e9\u9635\u7684\u9006\u77e9\u9635",
        "\u8001\u5e08\u4e71\u7b54\u4e00\u6c14\u88c5\u5feb\uff0c\u6211\u53d1\u73b0\u5168\u9519"
        "\u540e\u8bf4\u300c\u5c45\u7136\u5168\u662f\u968f\u4fbf\u7b54\u7684\uff01\uff1f"
        "\u300d\uff0c\u8fd8\u8bf4\u8981\u7ed9\u4ed6\u51c6\u5907\u201c\u5927\u8111\u7279"
        "\u8bad\u7a0b\u5e8f\u201d",
    ],
    "bond4": [
        "\u6211\u71ac\u591c\u5de5\u4f5c\uff0c\u7b2c\u4e8c\u5929\u7761\u8fc7\u5934\u4e86",
        "\u88ab\u770b\u5230\u7761\u76f8\u6216\u8fdf\u5230\uff0c\u6211\u4f1a\u975e\u5e38"
        "\u614c\u4e71\u5e76\u627e\u501f\u53e3",
    ],
    "bond5": [
        "\u6211\u4e00\u76f4\u5728\u7ec3\u201c\u6251\u514b\u8138\u201d\uff0c\u60f3\u85cf\u4f4f"
        "\u81ea\u5df1\u7684\u8868\u60c5",
        "\u4f46\u6211\u4e00\u6fc0\u52a8\u5c31\u7834\u529f\uff0c\u5fc3\u4e8b\u5168\u5199\u5728"
        "\u8138\u4e0a",
        "\u6211\u5f88\u5728\u610f\u201c\u88ab\u770b\u7a7f\u201d\u8fd9\u4ef6\u4e8b",
    ],
}


def patch_floor():
    t = io.open(COMPARE, encoding="utf-8").read()
    t = t.replace("NOISE_FLOOR = 2.0          # percentage points, from paired-run measurements",
                  "NOISE_FLOOR = 3.5          # measured spread between identical builds was up to 3.5")
    io.open(COMPARE, "w", encoding="utf-8", newline="\n").write(t)
    print("compare: noise floor -> 3.5")


def patch_facts():
    t = io.open(SRC, encoding="utf-8").read()
    changed = 0
    for eid, facts in FIRST.items():
        i = t.find('"id": "%s"' % eid)
        assert i > 0, "event %s not found" % eid
        j = t.find('"facts": [', i)
        assert j > i, "facts missing for %s" % eid
        k = t.find(']', j)
        assert k > j, "facts not closed for %s" % eid
        t = t[:j] + '"facts": ' + json.dumps(facts, ensure_ascii=True) + t[k + 1:]
        changed += 1
    io.open(SRC, "w", encoding="utf-8", newline="\n").write(t)
    print("build_canon: %d events rewritten in first person" % changed)


if __name__ == "__main__":
    patch_floor()
    patch_facts()
    sys.exit(0)
