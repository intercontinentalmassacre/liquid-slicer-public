"""Modeling tools shared by committed edits and their transient scene previews."""

from build_plate import place_pasted, place_primitive, position_hole, primitive, resize_selection
from mesh_boolean import OPERATIONS, boolean_plate, primitive_boolean


def edit_primitive(parts, selection, message, bed, points, drains, links, cancel):
    operation = message.get("operation", "separate")
    if operation != "separate" and (operation not in (*OPERATIONS, "cutter") or len(selection) != 1):
        raise ValueError("Выберите одну модель и действие с примитивом.")
    added = primitive(message.get("kind"), message.get("dimensions"), cancel=cancel)
    if operation == "separate":
        if message["kind"] == "cylinder":
            width, height, depth = map(float, message["dimensions"])
            if width == height:
                # The primitive mesh is centred on its construction origin.
                added = added.with_features([dict(operation="new", shape="circle", plane="XY",
                                                   u=0., v=0., width=width, height=height,
                                                   depth=depth, offset=-depth / 2)])
        try:
            added = place_pasted(parts, [added], bed)[0]
        except ValueError:
            pass  # Oversized figures remain editable at the bed centre, as on import.
    elif operation == "cutter":
        added = place_primitive(added, selection[0], cutter=True)
    else:
        return primitive_boolean(parts, selection[0], added, operation, points, drains, links, cancel=cancel)
    return parts + [added], [added.id], None


def cad_aux_preview(action, parts, ids, message, bed, cancel):
    originals = {p.id: p for p in parts}
    selection = [originals[key] for key in ids]
    if action == "add_primitive":
        edited, _, _ = edit_primitive(parts, selection, message, bed, [], [], [], cancel)
    elif action == "boolean":
        edited, _, _ = boolean_plate(parts, selection, message.get("operation"),
                                     message.get("base"), [], [], cancel=cancel)
    elif action == "size_selection":
        edited = resize_selection(parts, ids, message.get("dimensions"))
    elif action == "position_hole":
        edited = position_hole(parts, ids, message)
    else:
        raise ValueError("Эта операция не поддерживает предпросмотр.")
    changed = [p for p in edited if originals.get(p.id) is not p]
    unchanged = {p.id for p in edited if originals.get(p.id) is p}
    return changed, [p.id for p in parts if p.id not in unchanged]
