"""Bridge the native indexed-mesh repair to plate geometry and surface annotations."""
from bisect import bisect_right
from collections import Counter
from dataclasses import replace
import json
import subprocess
from uuid import uuid4

import numpy as np
import trimesh
from build_plate import direction_basis, shell_faces, world_vertices
from support_links import live_links, map_links
from surface_transfer import SurfaceTransfer


COATED = "coated-outer-surface"
REPAIR_MODES = ("auto", "advanced", "small-holes", "all-holes", "orientation", COATED)
REMOVED = 0xffffffff


def validate_mode(mode):
    if mode not in REPAIR_MODES:
        raise ValueError("Неизвестный режим ремонта сетки.")


def _run_repair(codec, part, mode):
    vertices = np.ascontiguousarray(part.original, dtype="<f8")
    request = b"".join((len(vertices).to_bytes(4, "little"), vertices.tobytes(), part.faces.astype("<u4", copy=False).tobytes()))
    command = [str(codec), "repair-mesh"]
    if mode != "auto":
        command.extend(("--mode", mode))
    result = subprocess.run(command, input=request, capture_output=True)
    if result.returncode:
        detail = result.stderr.decode(errors="replace").strip().removeprefix("Error: ")
        raise ValueError(f"{part.name} — {detail}")
    offset = result.stdout.index(b"\n") + 1
    report = json.loads(result.stdout[:offset])
    vertex_bytes = report["vertex_count"] * 24 if mode == COATED else 0
    if len(result.stdout) - offset != vertex_bytes + (report["face_count"] * 3 + len(part.faces)) * 4:
        raise ValueError("Неполный результат ремонта сетки.")
    faces = np.frombuffer(result.stdout, dtype="<u4", count=report["face_count"]*3,
                          offset=offset+vertex_bytes).reshape(-1, 3)
    mapping = np.frombuffer(result.stdout, dtype="<u4", offset=offset+vertex_bytes+faces.nbytes)
    original = (np.frombuffer(result.stdout, dtype="<f8", count=report["vertex_count"]*3,
                              offset=offset).reshape(-1, 3) if mode == COATED else part.original)
    if mode == COATED and (not len(faces) or not np.isfinite(original).all() or faces.max() >= len(original)
                           or np.any((mapping >= len(faces)) & (mapping != REMOVED))):
        raise ValueError(f"{part.name} — повреждена наружная оболочка.")
    return report, original, faces, mapping


def _coated_part(part, original, faces, instance):
    if np.array_equal(part.original, original):
        return replace(part, faces=faces.copy(), instance=instance)
    rotation = trimesh.transformations.euler_matrix(*np.radians(part.angles))[:3, :3]
    transform = rotation * (np.asarray(part.scale)/100)
    was = part.original @ transform.T
    before = (was.min(axis=0) + was.max(axis=0))/2
    oriented = original @ transform.T
    low, high = oriented.min(axis=0), oriented.max(axis=0)
    center = (low+high)/2
    # Changes in bounds move the displayed center, while the local geometry stays in place.
    shift = center-before
    xyz = np.ascontiguousarray(oriented-center, dtype="<f4")
    size = tuple(np.ptp(xyz, axis=0).tolist())
    return replace(part, original=original.copy(), faces=faces.copy(), xyz=xyz, instance=instance,
                   size=size, base_size=tuple(np.ptp(original, axis=0).tolist()),
                   xy=tuple(np.asarray(part.xy)+shift[:2]),
                   bottom=float(part.bottom+shift[2]+(part.size[2]-size[2])/2))


def repair_part(codec, part, mode="auto"):
    validate_mode(mode)
    report, original, faces, remap = _run_repair(codec, part, mode)
    if np.array_equal(faces, part.faces) and (mode != COATED or np.array_equal(original, part.original)):
        return part, None, report
    # Keep pre-compaction indices to permute weights on reversed duplicates.
    mapping = remap, faces
    instance = uuid4().hex
    if mode == COATED:
        report["coated_parts"] = 1
        report["coated_new_faces"] = len(faces) - len(np.unique(remap[remap != REMOVED]))
        return _coated_part(part, original, faces, instance), mapping, report
    if mode not in ("auto", "advanced"):
        return replace(part, faces=faces.copy(), instance=instance), mapping, report
    used, inverse = np.unique(faces.ravel(), return_inverse=True)
    if len(used) == len(part.original):
        return replace(part, faces=faces.copy(), instance=instance), mapping, report

    report["open_edge_sample"] = np.searchsorted(used, report["open_edge_sample"]).tolist()
    original = part.original[used]
    xyz = part.xyz[used]
    low, high = xyz.min(axis=0), xyz.max(axis=0)
    center = (low+high)/2
    fixed = replace(part, original=original, faces=inverse.reshape(-1, 3).astype("<u4"),
                    xyz=np.ascontiguousarray(xyz-center, dtype="<f4"), size=tuple((high-low).tolist()),
                    base_size=tuple(np.ptp(original, axis=0).tolist()),
                    xy=tuple(np.asarray(part.xy)+center[:2]), bottom=part.bottom+float(low[2])+part.size[2]/2,
                    instance=instance)
    return fixed, mapping, report


def _coat_relocation(old, new, remap):
    source, target = world_vertices(old), world_vertices(new)
    transfer = None

    def relocate(index, mark):
        nonlocal transfer
        _, u, v, *extra = mark
        dest = int(remap[index])
        if dest != REMOVED:
            previous = old.original[old.faces[index]]
            current = new.original[new.faces[dest]]
            matches = np.all(current[:, None] == previous[None, :], axis=2)
            if np.all(matches.sum(axis=1) == 1) and np.all(matches.sum(axis=0) == 1):
                _, u, v = np.asarray([1-u-v, u, v])[matches.argmax(axis=1)].tolist()
                if len(extra) == 3:
                    direction = np.asarray(extra) @ direction_basis(source[old.faces[index]])
                    extra = np.linalg.solve(direction_basis(target[new.faces[dest]]).T, direction).tolist()
                return [dest, u, v, *extra]
        if transfer is None:
            transfer = SurfaceTransfer(new, distance=max(5e-6, max(old.size + new.size)*2e-7), indexed=True)
        return transfer.transfer(source[old.faces[index]], mark, unambiguous=True)

    return relocate


def repair_plate(codec, parts, chosen, points, drains, *, links=(), mode="auto"):
    validate_mode(mode)
    fixed_parts = []
    face_starts, mappings = [], []
    summary = Counter()
    changed = False
    edges = []
    old_start = new_start = vertex_start = 0
    for p in parts:
        fixed, mapping = p, None
        if p.id in chosen:
            fixed, mapping, report = repair_part(codec, p, mode)
            sample = report.pop("open_edge_sample")
            edges.extend((a + vertex_start, b + vertex_start) for a, b in sample[:4096-len(edges)])
            summary.update(report)
            changed |= mapping is not None
        vertex_start += len(fixed.xyz)
        fixed_parts.append(fixed)
        face_starts.append(old_start)
        mappings.append((new_start, mapping))
        old_start += len(p.faces)
        new_start += len(fixed.faces)

    coats = {}

    def relocate(mark):
        face, u, v, *extra = mark
        if not 0 <= face < old_start:
            return None
        owner = bisect_right(face_starts, face) - 1
        index = face - face_starts[owner]
        start, mapping = mappings[owner]
        if mapping is not None:
            if mode == COATED:
                if owner not in coats:
                    coats[owner] = _coat_relocation(parts[owner], fixed_parts[owner], mapping[0])
                moved = coats[owner](index, mark)
                return [start + moved[0], *moved[1:]] if moved is not None else None
            dest = int(mapping[0][index])
            if dest == REMOVED:
                return None
            old_face, new_face = parts[owner].faces[index], mapping[1][dest]
            if not np.array_equal(old_face, new_face):
                weights = dict(zip(old_face, (1-u-v, u, v)))
                _, u, v = (weights[i] for i in new_face)
                if len(extra) == 3:
                    xyz = parts[owner].xyz
                    direction = np.asarray(extra) @ direction_basis(xyz[old_face])
                    extra = np.linalg.solve(direction_basis(xyz[new_face]).T, direction).tolist()
            index = dest
        return [start + index, u, v, *extra]

    mapped = (points, drains, links)
    if changed:
        contacts, holes = ([mark for old in source if (mark := relocate(old)) is not None]
                           for source in (points, drains))
        summary["lost_marks"] = len(points) + len(drains) - len(contacts) - len(holes)
        mapped_links = [link for link in map_links(links, relocate)
                        if link["kind"] != "brace" or link["source"] != link["target"]]
        mapped_links = live_links(mapped_links, contacts)
        summary["lost_links"] = len(links) - len(mapped_links)
        mapped = contacts, holes, mapped_links
    return fixed_parts, mapped, changed, summary, edges


FIXED_DEFECTS = (("duplicates", "дубли"), ("degenerate", "вырожденные грани"),
                 ("flipped", "переориентированные грани"), ("holes", "закрытые отверстия"))
REMAINING_DEFECTS = (("open_edges", "открытые рёбра"), ("non_manifold", "рёбра с тремя и более гранями"),
                     ("conflicts", "оболочки с противоречивой ориентацией"),
                     ("remaining_duplicates", "дублирующиеся грани"),
                     ("remaining_degenerate", "вырожденные грани"),
                     ("inconsistent_edges", "рёбра с несогласованными направлениями граней"),
                     ("non_manifold_vertices", "немногообразные вершины"))

INSPECTION_COUNTS = REMAINING_DEFECTS + (
    ("inverted_shells", "вывернутые наружные оболочки"),
    ("intersection_pairs", "пересекающиеся или соприкасающиеся пары граней"),
    ("redundant_shells", "лишние оболочки внутри сплошного материала"),
)


def detect_errors(codec, selected):
    results = []
    for part in selected:
        row = dict(name=part.name, defects=[], details=[])
        try:
            report = _run_repair(codec, part, "inspect")[0]
            row["defects"] = [(label, report[key]) for key, label in INSPECTION_COUNTS if report.get(key)]
            row["details"].append(("компоненты по общим рёбрам", len(shell_faces(part))))
            if count := report.get("intersection_faces_unchecked"):
                row["details"].append(("грани с неполной проверкой пересечений", count))
            if count := report.get("redundant_shells_unchecked"):
                row["details"].append(("оболочки без проверки на избыточность", count))
            if count := report.get("inverted_shells_unchecked"):
                row["details"].append(("оболочки без проверки наружной ориентации", count))
        except (ValueError, OSError) as exc:
            row["error"] = str(exc)
        results.append(row)
    return results


def _describe_counts(summary, defects):
    return ", ".join(f"{label} ({summary[k]})" for k, label in defects if summary[k])


def _describe_fixed(summary):
    fixed = _describe_counts(summary, FIXED_DEFECTS)
    if summary["warped_holes"]:
        fixed += f", из них с неплоским контуром ({summary['warped_holes']})"
    if summary["removed_shells"]:
        label = "поглощённые оболочки" if summary["coated_parts"] else "лишние внутренние оболочки"
        removed = (f"{label} ({summary['removed_shells']}, "
                   f"граней — {summary['removed_shell_faces']})")
        fixed = ", ".join(filter(None, (fixed, removed)))
    coated = _describe_counts(summary, (("removed_non_manifold_faces", "удалённые мешающие грани"),
                                        ("coated_new_faces", "новые грани")))
    if coated:
        fixed = ", ".join(filter(None, (fixed, coated)))
    return fixed


def preview_repair(codec, selected, mode="auto", *, parts=None, points=(), drains=(), links=()):
    validate_mode(mode)
    if mode == COATED:
        _, _, changed, summary, _ = repair_plate(codec, selected if parts is None else parts,
                                                 {p.id for p in selected}, points, drains, links=links, mode=mode)
        if not changed:
            return "Наружная оболочка уже пригодна. Изменений не ожидается."
        fixed = _describe_fixed(summary)
        count = summary["coated_parts"]
        text = f"Будет построена наружная оболочка. Деталей с изменениями — {count}."
        if fixed:
            text += " " + fixed.capitalize() + "."
        return text + _describe_losses(summary, preview=True)
    summary = Counter()
    keys = [key for key, _ in FIXED_DEFECTS + REMAINING_DEFECTS] + [
        "warped_holes", "removed_shells", "removed_shell_faces"]
    for part in selected:
        report = _run_repair(codec, part, mode)[0]
        summary.update({key: report.get(key, 0) for key in keys})
    fixed = _describe_fixed(summary)
    remaining = _describe_counts(summary, REMAINING_DEFECTS)
    if not fixed and not remaining:
        return "Проверенные дефекты не обнаружены."
    planned = f"Исправления — {fixed}." if fixed else "Автоматических исправлений нет."
    left = f"Останутся {remaining}." if remaining else "Остаточных дефектов не ожидается."
    return planned + " " + left


def _describe_losses(summary, *, preview=False):
    text = ""
    if summary["lost_marks"]:
        label = "Будет утрачено" if preview else "Утрачено"
        text += f" {label} привязок к граням — {summary['lost_marks']}."
    if summary["lost_links"]:
        label = "Будет удалено" if preview else "Удалено"
        text += f" {label} ручных связей опор — {summary['lost_links']}."
    return text


def describe(summary, changed, mode="auto"):
    fixed = _describe_fixed(summary)
    if mode == COATED:
        if not changed:
            return "Наружная оболочка уже пригодна. Сетка сохранена."
        text = f"Наружная оболочка построена. Деталей с изменениями — {summary['coated_parts']}."
        if fixed:
            text += " " + fixed.capitalize() + "."
        return text + _describe_losses(summary)
    remaining = _describe_counts(summary, REMAINING_DEFECTS)
    text = "Ремонт выполнен." if changed else "Сетка проверена."
    if changed and fixed:
        text += " " + fixed.capitalize() + "."
    if remaining:
        text += " Требуют проверки " + remaining + "."
    elif not changed:
        text += " Проверенные дефекты не обнаружены."
    return text + _describe_losses(summary)
