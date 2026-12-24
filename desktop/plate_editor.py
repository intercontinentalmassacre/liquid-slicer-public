"""Desktop commands for multiple build plates."""
from dataclasses import replace
from pathlib import Path
import threading

import numpy as np

from build_plate import check_layout, combined, layout_options
import project_file
from resin_editor import MACHINES, JobCancelled, check_cancelled
from virtual_plates import Plate, RaftLayoutChange, arrange_plates, arrange_selection, message_marks, plate_name, raft_unit_indices, remap_marks


LOCKED_EDITS = frozenset({
    "open", "replace_model", "plane_cut", "repair", "edit_faces", "auto_orient", "boolean",
    "surface_text", "finish_edge", "cad_extrude", "cad_linear_pattern", "cad_circular_pattern", "edit_edge_feature", "set_feature_tip", "remove_feature", "add_drain_plug", "bake_cavity", "bake_texture", "mirror_supports",
    "group", "ungroup", "group_transform", "orient", "reset_scale", "mirror", "place_face", "align_faces", "duplicate",
    "arrange", "remove", "cut", "paste", "undo_plate", "redo_plate", "split_objects", "set_instances",
    "merge_objects", "rename", "add_primitive", "center_selection", "drop_selection", "fit_selection",
    "convert_units", "size_selection", "position_hole", "part_settings", "part_flags", "import_supports",
    "preview_repair_triangle", "add_repair_triangle",
})

PLATE_COMMANDS = {"plate_switch", "plate_add", "plate_copy", "calibration_plate", "plate_rename", "plate_lock", "plate_remove", "part_flags"}


class PlateEditor:
    def init_plates(self):
        self.plates = [Plate("Стол 1")]
        self.active_plate = 0
        self.undo_stack, self.redo_stack = self.plates[0].undo, self.plates[0].redo

    def plate_state(self):
        return {"active": self.active_plate, "rows": [
            dict(name=p.name, locked=p.locked, parts=len(p.parts),
                 printable=sum(x.print_enabled for x in p.parts)) for p in self.plates]}

    def plate_history(self):
        return dict(plate=self.active_plate, undo=bool(self.undo_stack), redo=bool(self.redo_stack))

    def remember_plate(self, message):
        plate = self.plates[self.active_plate]
        plate.parts = self.parts
        plate.selected = [p.id for p in self.selection(message)]
        plate.marks = message_marks(message)
        return plate

    def show_plate(self, target):
        self.active_plate = target
        plate = self.plates[target]
        self.undo_stack, self.redo_stack = plate.undo, plate.redo
        self.commit_layout(plate.parts, plate.selected, {}, marks=plate.marks, history=False, preserve_floor=True)

    def next_plate_name(self):
        names = {p.name for p in self.plates}
        for i in range(1, len(names) + 2):
            name = f"Стол {i}"
            if name not in names:
                return name

    def edit_virtual_plate(self, message):
        cmd = message["cmd"]
        active = self.remember_plate(message)
        if cmd == "plate_switch":
            target = message["target"]
            if type(target) is not int or not 0 <= target < len(self.plates):
                raise ValueError("Стол больше недоступен.")
            self.show_plate(target)
        elif cmd == "calibration_plate":
            from calibration_plate import calibration_parts

            kind = message.get("kind")
            parts = calibration_parts(kind, MACHINES[self.printer], message.get("exposure"), message.get("base"))
            label = "Калибровка экспозиции" if kind == "exposure" else "Калибровка посадок"
            names = {p.name for p in self.plates}
            name = label if label not in names else f"{label} · {self.next_plate_name()}"
            self.plates.append(Plate(name, parts, [parts[0].id]))
            self.show_plate(len(self.plates) - 1)
        elif cmd in ("plate_add", "plate_copy"):
            name = self.next_plate_name()
            if cmd == "plate_add":
                plate = Plate(name)
            else:
                plate = active.copy(plate_name(message.get("name", name)), self.group_numbers)
            self.plates.append(plate)
            self.show_plate(len(self.plates) - 1)
        elif cmd == "plate_remove":
            if len(self.plates) == 1 or active.parts or active.locked:
                raise ValueError("Можно убрать пустой незаблокированный стол.")
            self.plates.pop(self.active_plate)
            self.show_plate(min(self.active_plate, len(self.plates) - 1))
        elif cmd == "part_flags":
            field = message["field"]
            value = message["value"]
            if field not in ("hidden", "print_enabled") or type(value) is not bool:
                raise ValueError("Проверьте параметры видимости и печати.")
            selection = self.selection(message)
            eligible = [p for p in selection if not p.cutter] if field == "print_enabled" else selection
            changed = {p.id for p in eligible if getattr(p, field) != value}
            if not changed:
                self.post_message({"plateIdle": True})
                return
            parts = [replace(p, **{field: value}) if p.id in changed else p for p in self.parts]
            selected = [p.id for p in selection]
            if field == "hidden":
                self.undo_stack.append(self.snapshot(message))
                self.redo_stack.clear()
                self.parts = active.parts = parts
                self.post_message({"partVisibility": dict.fromkeys(changed, value), "plateIdle": True})
            else:
                self.commit_layout(parts, selected, message, preserve_floor=True)
        else:
            if cmd == "plate_rename":
                active.name = plate_name(message["name"])
            else:
                active.locked = not active.locked
            self.post_message({"plates": self.plate_state(), "plateIdle": True})

    def distribute_plates(self, layouts, source, selected, message, overlap):
        plate = self.plates[self.active_plate]
        marks = [remap_marks(source, parts, message_marks(message)) for parts in layouts]
        previous = RaftLayoutChange(self.snapshot(message), plate.raft_overlap)
        overflow = len(layouts) > 1
        text = f"Модели расставлены на столах: {len(layouts)}." if overflow else "Модели расставлены."
        self.commit_layout(layouts[0], selected, message, marks=marks[0], history=False,
                           preserve_floor=True, result_text=text)
        plate.raft_overlap = overlap
        self.redo_stack.clear()
        if overflow:
            # Earlier snapshots can refer to models now living on other plates.
            self.undo_stack.clear()
        else:
            self.undo_stack.append(previous)
        for parts, carried in zip(layouts[1:], marks[1:]):
            self.plates.append(Plate(self.next_plate_name(), parts, [p.id for p in parts if p.id in selected],
                                     carried, raft_overlap=overlap))
        if overflow:
            self.post_message({"plates": self.plate_state()})

    @staticmethod
    def layout_bed(bed, job):
        # Exposure scales the geometry from the build plate centre.
        factor = 1 - (job or {}).get("resin", {}).get("shrinkage", 0) / 100
        return tuple(size * factor for size in bed)

    def raft_preview(self, job, models, marks, units, floor, cancel):
        check_cancelled(cancel)
        points, _, links = marks
        if job["mode"] == "manual" and not points:
            return []
        xyz, faces, offset = combined(models)
        local_floor = float(xyz[:, 2].min()) + floor-min(p.bottom for p in models)
        spec = {**job, "points": points, "drains": [], "supportLinks": links, "cavitySupports": False,
                "resin": {**job["resin"], "hollow": 0, "shrinkage": 0}, "_raftUnits": units}
        settings = [{k: p.settings[k] for k in ("diameter", "density") if k in p.settings} for p in models]
        run, _, _ = self.slice_work("preview", spec, models[0].name, xyz, faces,
                                   tuple(len(p.faces) for p in models), settings, offset, models, False,
                                   raft_floor=local_floor, cancel=cancel)
        return run(lambda _: None)

    def raft_measure(self, job, parts, marks, *, cancel=None):
        if not job or job["mode"] == "none" or job.get("raftStyle", "none") == "none":
            return None
        floor = min(p.bottom for p in parts if p.print_enabled) - float(job.get("elevation", 7))

        def measure(models):
            kept = remap_marks(parts, models, marks)
            units = [0]*len(models), [0]*len(kept[0])
            bounds = self.raft_preview(job, models, kept, units, floor, cancel)
            return bounds[0] if bounds else None

        return measure

    def pack_plates(self, parts, bed, marks, options, job, *, cancel=None, selection=None):
        measure = self.raft_measure(job, parts, marks, cancel=cancel) if any(p.print_enabled for p in parts) else None
        if selection is None:
            layouts = arrange_plates(parts, bed, marks[2], options=options, raft_bounds=measure)
        else:
            layouts = [arrange_selection(parts, bed, selection, marks[2], options=options, raft_bounds=measure)]
        if measure is None:
            return layouts

        # Generation on a packed bed accounts for the other models as support
        # obstacles. Recheck the actual raft envelopes before applying a layout.
        lift = float(job.get("elevation", 7))
        for layout in layouts:
            models = [part for part in layout if part.print_enabled]
            marks_on_bed = remap_marks(parts, models, marks)
            units = raft_unit_indices(models, marks_on_bed)
            floor = min(part.bottom for part in models) - lift
            bounds = self.raft_preview(job, models, marks_on_bed, units, floor, cancel)
            for i, (low, high) in enumerate(bounds):
                if any(low[k] < -bed[k]/2-.0001 or high[k] > bed[k]/2+.0001 for k in (0, 1)):
                    raise ValueError("Подложка выходит за кромку стола. Проверьте размеры подложки и раскладку.")
                if not options.get("layoutRaftOverlap") and any(
                    all(min(high[k], end[k])-max(low[k], start[k]) > .0001 for k in (0, 1))
                    for start, end in bounds[:i]
                ):
                    raise ValueError("Пересекаются габариты подложек. Измените параметры раскладки или разрешите пересечение.")
        return layouts

    @staticmethod
    def apply_raft_layout(message, plate, models, marks):
        if plate.raft_overlap is None or message.get("raftStyle", "none") == "none":
            return message
        return {**message, "_raftUnits": raft_unit_indices(models, marks), "_raftOverlap": plate.raft_overlap}

    def arrange_virtual_plates(self, message):
        from gi.repository import GLib

        plate = self.remember_plate(message)
        options = layout_options(message.get("options") or {})
        selection = plate.selected if options["layoutScope"] == "selected" else None
        support_job = message.get("supportJob")
        bed = self.layout_bed(MACHINES[self.printer]["bed"], support_job)
        self.busy = True

        def finish(layouts, error):
            self.busy = False
            if not self.closed:
                if error:
                    self.post_message({"plateIdle": True, "text": error})
                else:
                    try:
                        overlap = plate.raft_overlap
                        if support_job and support_job.get("raftStyle", "none") != "none":
                            overlap = bool(options["layoutRaftOverlap"])
                        self.distribute_plates(layouts, plate.parts, plate.selected, message, overlap)
                    except Exception as exc:
                        self.post_message({"plateIdle": True, "text": str(exc)})
            return False

        def work():
            try:
                layouts = self.pack_plates(plate.parts, bed, plate.marks, options, support_job, selection=selection)
                GLib.idle_add(finish, layouts, None)
            except Exception as exc:
                GLib.idle_add(finish, None, str(exc))

        threading.Thread(target=work, daemon=True).start()

    def slice_data(self, message, name, xyz, faces, part_faces, part_settings):
        if message.get("batchProject"):
            self.remember_plate(message)
            message = {**message, "_batchPlates": (self.plates, self.active_plate)}
        if all(p.print_enabled for p in self.parts):
            active = self.plates[self.active_plate]
            job = self.apply_raft_layout(message, active, self.parts, message_marks(message))
            return super().slice_data(job, name, xyz, faces, part_faces, part_settings)
        return self.plate_slice_data(message, self.plates[self.active_plate], self.parts, self.parts)

    def plate_slice_data(self, message, plate, parts, render_parts=None):
        models = [p for p in parts if p.print_enabled]
        if not models:
            raise ValueError(f"На столе «{plate.name}» нет моделей для печати.")
        check_layout(models, MACHINES[message["device"]["model"]]["bed"])
        xyz, faces, offset = combined(models)
        points, drains, links = remap_marks(parts, models, message_marks(message))
        job = self.apply_raft_layout(
            {**message, "points": points, "drains": drains, "supportLinks": links}, plate, models, (points, drains, links))
        if render_parts is not None and len(models) != len(render_parts):
            render_offset = self.plate_offset
            centre_z = lambda mesh: min(p.bottom for p in mesh) + max(p.bottom+p.size[2] for p in mesh)
            job["_viewShift"] = np.array([offset[0] - render_offset[0], offset[1] - render_offset[1],
                                          (centre_z(models)-centre_z(render_parts))/2], dtype="<f4")
            job["_viewParts"] = (models, render_parts)
            job["_viewPoints"] = message["points"]
        return (job, plate.name, xyz, faces, tuple(len(p.faces) for p in models),
                [p.settings for p in models], offset, models, render_parts is not None)

    def slice_all_plates(self, message):
        self.remember_plate(message)
        targets = message.get("targets")
        plates = [(i, p) for i, p in enumerate(self.plates)
                  if (not targets or i in targets) and any(m.print_enabled for m in p.parts)]
        if not plates:
            raise ValueError("В проекте нет моделей для печати.")
        batch = bool(message.get("batch"))
        cancel = getattr(self, "batch_cancel", None) if batch else None
        mesh = message.get("batchMesh") if batch else None
        if mesh not in (None, "none", "stl", "obj", "3mf"):
            raise ValueError("Выберите формат сетки STL, OBJ или 3MF.")
        if not batch:
            bed = MACHINES[message["device"]["model"]]["bed"]
            for _, plate in plates:
                try:
                    check_layout([p for p in plate.parts if p.print_enabled], bed)
                except ValueError as exc:
                    raise ValueError(f"Стол «{plate.name}»: {exc}") from exc

        self.busy = True
        self.clear_layers()
        self.result = self.support_mesh = None
        project = message.get("batchProject")

        def work():
            files, errors, active_result = [], list(message.get("batchErrors", [])) if batch else [], {}
            for step, (index, plate) in enumerate(plates, 1):
                if cancel is not None and cancel.is_set():
                    break
                name = plate.name
                prefix = f"{step}/{len(plates)} · {name}"
                self.post_message({"text": prefix})
                output = None
                try:
                    job = {**message, **dict(zip(("points", "drains", "supportLinks"), plate.marks))}
                    job.pop("batchProject", None)
                    render = plate.parts if index == self.active_plate and message.get("token") else None
                    work_options = {"batch_mesh": None if mesh == "none" else mesh, "cancel": cancel} if batch else {}
                    check_cancelled(cancel)
                    run, output, printer = self.slice_work(
                        "slice", *self.plate_slice_data(job, plate, plate.parts, render), **work_options)
                    result = run(lambda status: self.post_message({"text": f"{prefix} · {status}"}))
                    files.append(str(output))
                    files.extend(result.pop("_batchMeshes", []))
                    if export_error := result.pop("_batchMeshError", None):
                        errors.append(f"Сетка стола «{name}»: {export_error}")
                    if index == self.active_plate:
                        self.result_material = message["resin"]["name"]
                        self.result_target = message["device"].get("ip", "") if message["device"].get("screenGain") else None
                        self.result = output, printer
                        active_result = result
                except JobCancelled:
                    break
                except Exception as exc:
                    if batch and output is not None and output.is_file() and str(output) not in files:
                        files.append(str(output))
                    errors.append(f"«{name}»: {exc}")
            cancelled = cancel is not None and cancel.is_set()
            if files and project and not cancelled:
                try:
                    reference = Path(files[0]).with_suffix(".liquid")
                    project_file.save_plates(reference, self.plates, self.active_plate, project)
                    files.append(str(reference))
                except (OSError, ValueError) as exc:
                    errors.append(f"Проект: {exc}")
            text = (f"Файлы сохранены в «{Path(files[0]).parent}»: " + ", ".join(Path(p).name for p in files)) if files else "Файлы печати не созданы."
            if cancelled:
                text = f"Партия отменена. {text}"
            if errors:
                text += " · " + " · ".join(errors)
            self.busy = False
            if batch:
                self.batch_cancel = None
            self.post_message({**active_result, "job": "slice_all", "done": True, "ready": self.result is not None, "text": text, "plateFiles": files, "batchDone": batch})

        threading.Thread(target=work, daemon=True).start()
