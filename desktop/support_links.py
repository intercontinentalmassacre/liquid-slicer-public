"""Model-space anchors for hand-built support connections."""
import math

import numpy as np

from build_plate import ranges, remap_contacts


MAX_LINKS = 2000


def anchor_key(mark):
    return tuple(mark[:3])


def checked_links(links, face_count, points):
    if not isinstance(links, list) or len(links) > MAX_LINKS:
        raise ValueError(f"Допустимо не более {MAX_LINKS} ручных связей.")
    contact_keys = {anchor_key(point) for point in points}
    result = []
    for link in links:
        if not isinstance(link, dict) or link.get("kind") not in ("branch", "brace"):
            raise ValueError("Неизвестный тип ручной связи.")
        branch = link["kind"] == "branch"
        keys = {"kind", "source", "target", "targetAt"}
        if not branch:
            keys.add("sourceAt")
        if link.keys() != keys:
            raise ValueError("Повреждена разметка ручной связи.")
        for key in ("source", "target"):
            mark = link[key]
            if (not isinstance(mark, list) or len(mark) != 3 or
                    type(mark[0]) is not int or not 0 <= mark[0] < face_count or
                    any(type(t) not in (int, float) or not 0 <= t <= 1 for t in mark[1:]) or
                    mark[1]+mark[2] > 1.000001):
                raise ValueError("Ручная связь должна быть привязана к поверхности модели.")
            if key == "target" or not branch:
                if anchor_key(mark) not in contact_keys:
                    raise ValueError("Стойка для ручной связи недоступна.")
                fraction = link[key+"At"]
                if type(fraction) not in (int, float) or not math.isfinite(fraction) or not .05 <= fraction <= .95:
                    raise ValueError("Некорректная высота крепления.")
        if not branch and link["source"] == link["target"]:
            raise ValueError("Выберите разные стойки.")
        result.append(link)
    return result


def live_links(links, points):
    keys = {anchor_key(point) for point in points}
    return [link for link in links if anchor_key(link["target"]) in keys and
            (link["kind"] == "branch" or anchor_key(link["source"]) in keys)]


def map_links(links, map_anchor):
    result = []
    for link in links:
        source, target = (map_anchor(link[key]) for key in ("source", "target"))
        if source is not None and target is not None:
            result.append({**link, "source": source, "target": target})
    return result


def remap_links(old, new, links):
    if not links:
        return []
    new_parts = {p.id:p for p in new}
    compatible = [(a, b) for p, a, b in ranges(old) if p.id in new_parts and
                  (p.faces is new_parts[p.id].faces or
                   p.mirrored != new_parts[p.id].mirrored or
                   np.array_equal(p.faces, new_parts[p.id].faces))]

    def remap(mark):
        if not any(a <= mark[0] < b for a, b in compatible):
            return None
        result = remap_contacts(old, new, [mark])
        return result[0] if result else None

    return map_links(links, remap)


def engine_links(links, points, to_position, contact_diameter):
    indices = {anchor_key(point): i for i, point in enumerate(points)}
    result = []
    for link in links:
        source = link["source"]
        row = dict(kind=link["kind"], target=[indices[anchor_key(link["target"])], link["targetAt"]])
        if link["kind"] == "branch":
            row["source"] = to_position(source)
            diameter = contact_diameter(source)
            if diameter is not None:
                row["contact_diameter"] = diameter
        else:
            row["source"] = [indices[anchor_key(source)], link["sourceAt"]]
        result.append(row)
    return result
