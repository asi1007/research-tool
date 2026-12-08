from __future__ import annotations

import re
import unicodedata

_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_LENGTH = r"mm|cm|μm|ミクロン|m|インチ|inch(?:es)?|㎜|㎝|メートル|センチ(?:メートル)?|ミリ(?:メートル)?"
_UNIT = rf"mg|kg|g|m[Ll]|L|l|cc|{_LENGTH}|グラム|キログラム|ミリリットル|リットル"
_MULTIPLY = r"[×xX*＊]"
_AXIS = r"[幅奥行縦横高さ厚長さ径約]*"
_RANGE_VALUE = rf"{_NUMBER}(?:\s*[-~〜–]\s*{_NUMBER})?"
_AXIS_VALUE = rf"{_RANGE_VALUE}(?:\s*(?:{_LENGTH})(?![A-WYZa-wyz]))?"
_AXIS_SEPARATOR = rf"\s*{_MULTIPLY}\s*{_AXIS}\s*"
_DIMENSIONS = re.compile(
    rf"(?<![0-9A-Za-z.])(?P<dimensions>{_AXIS_VALUE}{_AXIS_SEPARATOR}"
    rf"(?:{_AXIS_VALUE}{_AXIS_SEPARATOR})?{_RANGE_VALUE}(?:\+{_NUMBER})?\s*(?:{_LENGTH})(?![A-Za-z]))"
)
_AMOUNT = re.compile(
    rf"(?<![0-9A-Za-z.+])(?P<number>{_NUMBER})(?:\s*(?P<first_unit>{_UNIT})?\s*[-~〜–]\s*(?P<end>{_NUMBER}))?"
    rf"\s*(?P<unit>{_UNIT})(?![A-Za-z0-9²³/])"
)
_COUNT_UNIT = r"個|本|枚|足|袋|組|箱|巻|粒|点|セット|パック|冊|ペア|台|脚|玉|束|缶|包|ピース|ロール"
_LABELED_AXES = re.compile(r"(?<![A-Za-z0-9])[WDH](?=\d)|(?<=[×xX])[WDLH](?=\d)")
_NAMED_SIZE = re.compile(r"(?<![A-Za-z0-9])((?:A[0-6]|B[0-6])(?:\s*サイズ)?|(?:XXXL|XXL|XL|XS|SS|LL|S|M|L)\s*サイズ)(?![A-Za-z0-9])")
_ALTERNATIVE_COUNT = re.compile(r"\d\s*/\s*$")
_ACCESSORY = re.compile(r"(?:電池|バッテリー|カラビナ|ナスカン|窓パネル|クランプ|替刃|ノズル|ホース|ブレード|フィルター|ビット)\s*$")
_COUNT = re.compile(rf"(?<![A-Za-z\d.])({_NUMBER})\s*(?:{_COUNT_UNIT})(?!用|対応|あたり|当たり|分|に|まで|収納|入る|ずつ|骨|刃|関節|相当|充電|自動|同時|付き|付属|替刃|ビット|付|クランプ|[A-Za-z])")
_REPEATED_COUNT = re.compile(rf"{_MULTIPLY}\s*(\d+)\s*(?:{_COUNT_UNIT})(?!用|対応|分)")
_TRAILING_COUNT = re.compile(r"\s*×\s*(\d+)\s*$")
_FOREIGN = re.compile(
    r"(?:梱包|パッケージ|外箱|配送時|発送時|包装)\s*(?:サイズ|重量|寸法|重さ)?\s*[:：]?\s*(?:約\s*)?$"
    r"|(?:耐荷重|最大荷重|最大風速|有効範囲|適合|対応サイズ|画面サイズ|適応|対応機種|適用サイズ)\s*[:：]?\s*(?:約\s*)?$"
)
_COMPATIBLE = re.compile(r"\s*(?:まで)?\s*(?:対応|(?:ボトル|機器|モニター|PC|鉛筆)対応|有効範囲|用(?:ケース|カバー|フィルム))")
_UNIT_NAMES = {
    "グラム": "g", "キログラム": "kg", "ミリリットル": "mL", "リットル": "L",
    "メートル": "m", "センチメートル": "cm", "センチ": "cm",
    "ミクロン": "μm", "ミリメートル": "mm", "ミリ": "mm", "ml": "mL", "l": "L",
}


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def _unit_text(unit: str) -> str:
    return _UNIT_NAMES.get(unit, unit)


def _is_product_spec(text: str, start: int, end: int) -> bool:
    return not _FOREIGN.search(text[max(0, start - 24):start]) and not _COMPATIBLE.match(text[end:])


def _dimension_text(text: str) -> str | None:
    axes = re.split(rf"\s*{_MULTIPLY}\s*{_AXIS}\s*", text)
    parsed = [re.fullmatch(rf"({_RANGE_VALUE}(?:\+{_NUMBER})?)\s*({_LENGTH})?", axis.strip()) for axis in axes]
    if any(axis is None for axis in parsed) or not parsed[-1].group(2):
        return None
    numbers, units = zip(*(axis.groups() for axis in parsed))
    final_unit = _unit_text(units[-1])
    named_units = [_unit_text(unit) for unit in units if unit]
    if any(unit != final_unit for unit in named_units):
        return "×".join(number + (_unit_text(unit) if unit else "") for number, unit in zip(numbers, units))
    return "×".join(_range_text(number) for number in numbers) + final_unit


def _range_text(value: str) -> str:
    return re.sub(r"\s*[-~〜–]\s*", "-", value.replace(",", ""))


def _axis_parts(dimension: str) -> set[str]:
    numbers = dimension.split("×")
    unit = re.search(rf"({_LENGTH})$", numbers[-1])
    if len(numbers) < 2 or unit is None:
        return set()
    return {part + unit[0] for part in numbers[:-1] if part.isdigit()} | {numbers[-1]}


def _terminal_option_start(text: str) -> int | None:
    text = text.rstrip()
    if not text.endswith(")"):
        return None
    depth = 0
    for index in range(len(text) - 1, -1, -1):
        if text[index] == ")":
            depth += 1
        elif text[index] == "(":
            depth -= 1
            if not depth:
                return index + 1
    return None


def _specifications(title: str) -> tuple[list[str], str | None, str | None]:
    text = _LABELED_AXES.sub("", _normalize(title))
    spans = []
    features = []
    for match in _DIMENSIONS.finditer(text):
        value = _dimension_text(match["dimensions"])
        if value:
            spans.append(match.span())
            if _is_product_spec(text, *match.span()):
                features.append((match.start(), value))
    for match in _NAMED_SIZE.finditer(text):
        if _is_product_spec(text, *match.span()):
            size = match[1].replace(" ", "")
            if size[:1] in ("A", "B") and size[1:2].isdigit():
                size = size[:2]
            features.append((match.start(), size))
    pairs: list[tuple[int, str, str]] = []
    single_item_options: set[str] = set()
    option_start = _terminal_option_start(text)
    for match in _AMOUNT.finditer(text):
        if any(start <= match.start() < end for start, end in spans):
            continue
        if not _is_product_spec(text, *match.span()):
            continue
        unit = _unit_text(match["unit"])
        value = match["number"].replace(",", "")
        if last := match["end"]:
            first_unit = _unit_text(match["first_unit"]) if match["first_unit"] else unit
            value += (first_unit if first_unit != unit else "") + "-" + last.replace(",", "")
        value += unit
        features.append((match.start(), value))
        count = _REPEATED_COUNT.match(text[match.end():].lstrip())
        if count and int(count[1]) > 1:
            pairs.append((match.start(), value, count[1]))
        elif count and option_start is not None and match.start() >= option_start:
            single_item_options.add(value)
    counts = {
        match[1] for match in _COUNT.finditer(text)
        if match[1].isdigit()
        and int(match[1]) > 1
        and _is_product_spec(text, *match.span())
        and not _ALTERNATIVE_COUNT.search(text[:match.start()])
        and not _ACCESSORY.search(text[:match.start()])
    }
    unique_pairs = {(value, count) for _, value, count in pairs}
    if len(unique_pairs) > 1:
        selected_pairs = {(value, count) for pos, value, count in pairs if option_start is not None and pos >= option_start}
        paired_values = {value for _, value, _ in pairs}
        kept_values = {value for value, _ in selected_pairs} if len(selected_pairs) == 1 else set()
        features = [(pos, value) for pos, value in features if value not in paired_values - kept_values]
        unique_pairs = selected_pairs if kept_values else set()
        counts = set()
    paired_amount, paired_count = next(iter(unique_pairs)) if unique_pairs else (None, None)
    count = paired_count or (next(iter(counts)) if len(counts) == 1 else None)
    dimension_parts = {component for _, feature in features for component in _axis_parts(feature)}
    if option_start is not None:
        selected_specs = [value for pos, value in features if pos >= option_start]
        if selected_specs:
            repeated = {value for pos, value in features if pos < option_start} & set(selected_specs)
            if single_item_options and re.search(r"選べる|\d+種|\d+サイズ", text[:option_start]):
                repeated.update(single_item_options)
            if repeated:
                selected_units = {match[0] for value in repeated if (match := re.search(rf"(?:{_UNIT})$", value))}
                features = [
                    (pos, value) for pos, value in features
                    if value in repeated or not any(value.endswith(unit) for unit in selected_units)
                ]
    specs = list(dict.fromkeys(value for _, value in sorted(features) if value not in dimension_parts))
    return specs, count, paired_amount


def _comparison_key(text: str) -> str:
    key = re.sub(r"\s+", "", _normalize(text)).lower()
    return re.sub(r"(?<=\d)[x*](?=\d)", "×", key)


def add_title_specifications(name: str, source_title: str) -> str:
    if not name.strip() or not source_title.strip():
        return name

    specs, count, paired_amount = _specifications(source_title)
    current_specs, _, _ = _specifications(name)
    current_keys = {_comparison_key(spec) for spec in current_specs}
    current_keys.update(_comparison_key(part) for spec in current_specs for part in _axis_parts(spec))
    missing = [spec for spec in specs if _comparison_key(spec) not in current_keys]
    current_count = _TRAILING_COUNT.search(_normalize(name))
    count_present = count is None or bool(
        re.search(rf"×\s*{re.escape(count)}(?![\d.A-Za-z])", _normalize(name))
        or count in {match[1] for match in _COUNT.finditer(_normalize(name))}
    )

    if paired_amount in missing and current_count and current_count[1] == count:
        name = name[:current_count.start()].rstrip()
        count_present = False

    if not missing:
        return name if count_present else f"{name}×{count}"

    suffix = []
    for spec in missing:
        if spec == paired_amount and not count_present:
            spec += f"×{count}"
            count_present = True
        suffix.append(spec)
    if not count_present:
        suffix[-1] += f"×{count}"
    return f"{name} {' '.join(suffix)}"
