PROFILE = {
    "title": "青榫学坊·数控课节找课与误词分派",
    "summary": "学校创客教室将学员口语和拼写变体转成可预约的数控课程意图，保留待教务复核的未知词。",
    "direction": "查询理解、属性解析与教材引流",
    "object": "课节、年龄档、前置课和拼写重定向",
    "outcome": "返回可预约课节、意图证据和未知词待审单",
    "workflow": [
        "09:00 教务导入数控基础与演示课节",
        "09:10 搜索拼错的 cncc 并提取年龄和日期",
        "09:15 禁止低龄或前置课未达标的学生进入实操课节",
        "09:20 对未知设备叫法建一条待审词",
        "09:35 审核员将待审词重定向到标准词，查询重新命中课程",
    ],
}

RECORDS = [
    {"id": "cnc-demo", "kind": "lesson", "title": "数控入门观察课", "terms": ["cnc", "router", "intro"],
     "ages": [9, 16], "day": "2026-12-08", "minute": 600, "seats": 6, "requires": []},
    {"id": "cnc-wood", "kind": "lesson", "title": "木件数控观察课", "terms": ["cnc", "wood", "router", "intro"],
     "ages": [11, 18], "day": "2026-12-08", "minute": 645, "seats": 5, "requires": []},
    {"id": "cnc-fixture", "kind": "lesson", "title": "数控定位夹具实操", "terms": ["cnc", "fixture", "practice"],
     "ages": [14, 18], "day": "2026-12-08", "minute": 660, "seats": 4, "requires": ["intro"]},
    {"id": "cnc-monday", "kind": "lesson", "title": "周一数控入门", "terms": ["cnc", "intro"],
     "ages": [9, 16], "day": "2026-12-07", "minute": 600, "seats": 0, "requires": []},
    {"id": "laser-tour", "kind": "lesson", "title": "激光观察课", "terms": ["laser", "intro"],
     "ages": [9, 16], "day": "2026-12-08", "minute": 690, "seats": 9, "requires": []},
]
POLICY = {"aliases": {"数控": "cnc", "夹具": "fixture", "木件": "wood", "cncc": "cnc"},
          "maximum_edits": 1}
OTHER_POLICY = {"aliases": {**POLICY["aliases"], "小雕台": "router"}, "maximum_edits": 1}
DEMOS = [
    ({"text": "cncc age:10 date:2026-12-08"}, "cnc-demo"),
    ({"text": "cnc 木件 age:12 date:2026-12-08"}, "cnc-wood"),
    ({"text": "数控夹具 age:15 date:2026-12-08", "completed": ["intro"]}, "cnc-fixture"),
    ({"text": "fixture age:15 date:2026-12-08", "completed": ["intro"]}, "cnc-fixture"),
    ({"text": "fixture age:12 date:2026-12-08", "completed": ["intro"]}, None),
]
COMMANDS = {
    "queue-word": "按标准化未知词创建或累积待审计数",
    "approve-word": "审核词义并发布指向教材标准词的重定向",
    "change-seats": "登记课节余位并即时改变可预约结果",
}
