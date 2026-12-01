def _film(number: int) -> dict:
    if number <= 32:
        rack, fiber, grade = "东一架", "棉", "待复扫"
    elif number <= 48:
        rack, fiber, grade = "东二架", "丝", "待复扫"
    else:
        rack, fiber, grade = "西三架", "麻", "已归档"
    return {
        "code": f"JW-24-{number:03d}",
        "rack": rack,
        "fiber": fiber,
        "grade": grade,
        "access": "查阅限制" if 9 <= number <= 16 else "开放",
    }


SAMPLE = {
    "films": [_film(number) for number in range(1, 65)],
    "include": [
        {"dimension": "fiber", "values": ["棉", "丝"]},
        {"dimension": "grade", "values": ["待复扫"]},
    ],
    "exclude": [{"dimension": "access", "values": ["查阅限制"]}],
}
