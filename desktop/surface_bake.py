"""Run the expensive geometry edit in a worker and apply one plate-history step."""
from dataclasses import replace
from pathlib import Path
import threading
from uuid import uuid4

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk
import numpy as np
import trimesh

import app_dialogs
from build_plate import Part, place_pasted, placed_cavity_blocks, ranges, remap_contacts
from cavity_bake import bake_cavity
import resin_editor
from support_links import anchor_key, map_links
from surface_texture import bake_texture, load_heightmap


def start(editor, message):
    def fail(exc):
        editor.post_message({"plateIdle": True, "text": str(exc)})

    scene = editor.scene
    parts = editor.parts
    selection = editor.selection(message)
    if not scene or scene[0] != message.get("token") or len(selection) != 1:
        fail("Выберите одну модель.")
        return
    part, = selection
    first = next(start for p, start, _ in ranges(parts) if p.id == part.id)
    marks = ([m for m in message.get(key, [])] for key in ("points", "drains"))
    global_marks = tuple(marks)
    links = message.get("supportLinks", [])
    local_anchors = {anchor_key(link[key]) for link in links for key in ("source", "target")
                     if first <= link[key][0] < first+len(part.faces)}
    anchor_keys = sorted(local_anchors)
    anchor_marks = [[face-first, u, v] for face, u, v in anchor_keys]
    local = tuple([[face-first, *values] for face, *values in group if first <= face < first+len(part.faces)]
                  for group in global_marks)
    cavity = message["cmd"] == "bake_cavity"
    spec = message["spec"]

    def finish(data, error=None):
        if editor.closed:
            return False
        if error:
            fail(error)
        elif editor.scene is not scene or editor.parts is not parts:
            fail("Стол изменился, примените инструмент ещё раз.")
        else:
            replacement, mapped, mapped_anchors, plugs = data
            result = [replacement if p is part else p for p in parts]
            if plugs:
                try:
                    bed = resin_editor.MACHINES[editor.printer]["bed"]
                    for plug in plugs:
                        result.extend(place_pasted(result, [plug], bed))
                except ValueError:
                    fail("На столе нет места для пробок. Освободите место или отключите их добавление.")
                    return False
            unchanged = tuple(remap_contacts(parts, result, [
                m for m in group if not first <= m[0] < first+len(part.faces)]) for group in global_marks)
            carried = tuple(a + [[face+first, *values] for face, *values in b] for a, b in zip(unchanged, mapped))
            def anchor(mark):
                key = anchor_key(mark)
                if key in local_anchors:
                    value = mapped_anchors.get(key)
                    return [first+value[0], *value[1:]] if value is not None else None
                remote = remap_contacts(parts, result, [mark])
                return remote[0] if remote else None

            editor.commit_layout(result, replacement.id, message,
                                 marks=(*carried, map_links(links, anchor)), preserve_floor=True)
        return False

    def run(path=None):
        def work():
            try:
                plugs = []
                def save_plug(label, vertices, triangles):
                    plug = Part.load(f"{Path(part.name).stem} — {label}", vertices, triangles)
                    plugs.append(replace(plug, settings={"hollow": 0, "cavitySpacing": 0}))

                if cavity:
                    drains = resin_editor.drain_data(part.xyz, part.faces, local[1], geometry=spec.get("drainGeometry"))
                    blocks = placed_cavity_blocks(part, part.settings.get("cavityBlocks", []))
                    v, f, ancestry = bake_cavity(part.xyz, part.faces, {**spec, "blocks": blocks},
                                                 drains, editor.read_support_mesh,
                                                 save_plug=save_plug if spec.get("plugs") else None)
                    points, mapped_anchors = (carry_contacts(part, group, v, f, ancestry) for group in (local[0], anchor_marks))
                    mapped = ([point for point in points if point is not None], [])
                else:
                    image = load_heightmap(path) if path else None
                    v, f, (*mapped, mapped_anchors) = bake_texture(part.xyz, part.faces, spec, (*local, anchor_marks), image)
                low, high = v.min(axis=0), v.max(axis=0)
                center = (low+high)/2
                fitted = Part.load(part.name, v, f)
                settings = part.settings | {"hollow": 0, "cavitySpacing": 0} if cavity else part.settings
                if cavity:
                    settings.pop("cavityBlocks", None)
                    settings.pop("cavityBlockFrame", None)
                bottom = part.bottom+float(low[2])+part.size[2]/2
                replacement = replace(fitted, id=part.id, group=part.group, instance=uuid4().hex,
                                      xy=tuple(np.asarray(part.xy)+center[:2]),
                                      bottom=max(0., bottom), settings=settings, hidden=part.hidden, print_enabled=part.print_enabled, cutter=part.cutter)
                GLib.idle_add(finish, (replacement, mapped, dict(zip(anchor_keys, mapped_anchors)), plugs))
            except Exception as exc:
                GLib.idle_add(finish, None, str(exc))
        threading.Thread(target=work, daemon=True).start()

    if not cavity and spec["pattern"] == "png":
        dialog = Gtk.FileChooserDialog(title="Открыть PNG-карту высот", transient_for=editor.window,
                                       action=Gtk.FileChooserAction.OPEN)
        dialog.add_buttons("Отмена", Gtk.ResponseType.CANCEL, "Запечь", Gtk.ResponseType.ACCEPT)
        filt = Gtk.FileFilter()
        filt.set_name("Карты высот PNG")
        filt.add_mime_type("image/png")
        dialog.add_filter(filt)

        def opened(response):
            try:
                if response == Gtk.ResponseType.ACCEPT:
                    run(Path(app_dialogs.local_path(dialog.get_file())))
                else:
                    editor.post_message({"plateIdle": True})
            except (OSError, ValueError) as exc:
                fail(exc)
        app_dialogs.present_dialog(dialog, opened)
    else:
        run()


def carry_contacts(part, contacts, vertices, faces, ancestors):
    """Keep the contacts on surviving fragments of their original triangles."""
    known = {}
    needed = {mark[0] for mark in contacts}
    for i in np.flatnonzero(np.isin(ancestors, list(needed))):
        known.setdefault(ancestors[i], []).append(i)
    mapped = []
    for face, u, v, *extra in contacts:
        options = known.get(face, [])
        if not options:
            mapped.append(None)
            continue
        point = np.array([1-u-v, u, v]) @ part.xyz[part.faces[face]]
        bary = trimesh.triangles.points_to_barycentric(vertices[faces[options]], np.broadcast_to(point, (len(options), 3)))
        best = np.argmax(bary.min(axis=1))
        if bary[best].min() >= -1e-6:
            weights = np.clip(bary[best], 0, 1)
            weights /= weights.sum()
            mapped.append([int(options[best]), float(weights[1]), float(weights[2]), *extra])
        else:
            mapped.append(None)
    return mapped
