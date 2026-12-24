"""Plate snapshots, overflow packing, and face-index remapping."""
from bisect import bisect_right
from collections import deque
from dataclasses import dataclass, field, replace
from uuid import uuid4

from build_plate import ArrangementError, arrange, check_layout, remap_contacts
from support_links import map_links, remap_links


@dataclass
class Plate:
    name: str
    parts: list = field(default_factory=list)
    selected: list = field(default_factory=list)
    marks: tuple = field(default_factory=lambda: ([], [], []))
    locked: bool = False
    undo: deque = field(default_factory=lambda: deque(maxlen=20))
    redo: deque = field(default_factory=lambda: deque(maxlen=20))
    raft_overlap: bool | None = None

    def copy(self, name, group_numbers):
        groups = {g: next(group_numbers) for g in dict.fromkeys(p.group for p in self.parts)
                  if g is not None}
        parts = [replace(p, id=uuid4().hex, group=groups.get(p.group)) for p in self.parts]
        selected = [p.id for p, old in zip(parts, self.parts) if old.id in self.selected]
        return Plate(name, parts, selected, self.marks, raft_overlap=self.raft_overlap)


@dataclass
class RaftLayoutChange:
    snapshot: tuple
    overlap: bool | None


def remap_marks(old, new, marks):
    points, drains, links = marks
    return remap_contacts(old, new, points), remap_contacts(old, new, drains), remap_links(old, new, links)


def message_marks(message):
    return message.get("points", []), message.get("drains", []), message.get("supportLinks", [])


def offset_marks(marks, offset):
    def shift(mark):
        return [mark[0] + offset, *mark[1:]]
    points, drains, links = marks
    return [shift(p) for p in points], [shift(p) for p in drains], map_links(links, shift)


def plate_name(value):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 100 or any(ord(c) < 32 for c in value):
        raise ValueError("Введите название стола длиной от 1 до 100 символов.")
    return value.strip()


def packing_units(parts, links=()):
    """Keep groups and manually linked parts together during layout and slicing."""
    groups = {}
    units = {}
    ends = []
    offset = 0
    for p in parts:
        unit = [] if p.group is None else groups.setdefault(p.group, [])
        unit.append(p)
        units[p.id] = unit
        offset += len(p.faces)
        ends.append(offset)
    for link in links:
        a, b = (units[parts[bisect_right(ends, link[k][0])].id] for k in ("source", "target"))
        if a is not b:
            a.extend(b)
            units.update((p.id, a) for p in b)

    return list({id(unit): unit for unit in units.values()}.values())


def arrange_selection(parts, bed, selected, links=(), *, options=None, raft_bounds=None):
    ids = set(selected)
    if not any(p.id in ids and p.print_enabled for p in parts):
        raise ValueError("Выберите на столе модели для печати.")
    moving, fixed = [], []
    for unit in packing_units(parts, links):
        members = {p.id for p in unit}
        if members & ids:
            if members - ids:
                raise ValueError("Выделите целиком группы и модели, соединённые ручными опорами.")
            moving.append(unit)
        else:
            fixed.append(unit)

    try:
        layout = arrange(parts, bed, options=options, units=moving, fixed_units=fixed,
                         raft_bounds=raft_bounds)
    except ArrangementError as exc:
        raise ArrangementError("На текущем столе не хватает места для выделенных моделей. Измените зазор или разрешите поворот.") from exc
    check_layout([p for p in layout if p.print_enabled], bed,
                 fixed_ids={p.id for unit in fixed for p in unit})
    return layout


def raft_unit_indices(parts, marks):
    groups = {p.id: i for i, unit in enumerate(packing_units(parts, marks[2])) for p in unit}
    units = [groups[p.id] for p in parts]
    ends, end = [], 0
    for p in parts:
        end += len(p.faces)
        ends.append(end)
    contacts = [units[bisect_right(ends, mark[0])] for mark in marks[0]]
    return units, contacts


def arrange_plates(parts, bed, links=(), *, options=None, raft_bounds=None):
    printable = [p for p in parts if p.print_enabled]
    if not printable:
        return [parts]
    for p in printable:
        if p.bottom + p.size[2] > bed[2] + .0001:
            raise ValueError(f"За пределами печатного объёма: {p.name}")
    unique = packing_units(parts, links)
    enabled = [unit for unit in unique if any(p.print_enabled for p in unit)]

    cache = {}

    def cached_bounds(models):
        key = tuple((p.id, p.angles, p.xy) for p in models)
        if key not in cache:
            cache[key] = raft_bounds(models)
        return cache[key]

    def pack(bin_units):
        items = [p for unit in bin_units for p in unit]
        return arrange(items, bed, options=options, units=bin_units,
                       raft_bounds=cached_bounds if raft_bounds is not None else None)

    def extent(members, axis):
        printable = [p for p in members if p.print_enabled]
        return (max(p.xy[axis] + p.size[axis]/2 for p in printable)
                - min(p.xy[axis] - p.size[axis]/2 for p in printable))
    try:
        bins = [pack(enabled)]
    except ArrangementError:
        ordered = sorted(enabled, key=lambda unit: -extent(unit, 0)*extent(unit, 1))
        bins, packed_units = [], []
        for unit in ordered:
            for i, existing in enumerate(packed_units):
                try:
                    bins[i] = pack(existing + [unit])
                except ArrangementError:
                    continue
                existing.append(unit)
                break
            else:
                try:
                    bins.append(pack([unit]))
                except ArrangementError as exc:
                    raise ValueError(f"На стол не помещается «{unit[0].name}» с группой или ручными связями. {exc}") from exc
                packed_units.append([unit])

    located = {}
    for i, packed in enumerate(bins):
        check_layout([p for p in packed if p.print_enabled], bed)
        for part in packed:
            located[part.id] = i, part
    result = [[] for _ in bins]
    for part in parts:
        i, moved = located.get(part.id, (0, part))
        result[i].append(moved)
    return result
