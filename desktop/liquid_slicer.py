"""GTK desktop front end for the Liquid Slicer."""
import configparser
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime
import sys
import threading
from tempfile import TemporaryDirectory
from itertools import count, product
from pathlib import Path
from uuid import uuid4

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, GObject, Gtk
if sys.platform == "win32" or os.environ.get("LIQUID_WEB_BACKEND") == "chromium":
    from windows import webview as WebKit
else:
    gi.require_version("WebKit", "6.0")
    from gi.repository import WebKit
import numpy as np
import trimesh

import resin_editor as resin
import sla_profiles
import app_dialogs
import mesh_repair
import repair_triangle
import geometry_diagnostics
from cad_preview import (AUX_ACTIONS, CAD_ACTIONS, EXTRUSION_ACTIONS, CadPreviewWorker,
                         calculate_preview, encode_preview_chunk, run_cad_edit)
from support_links import MAX_LINKS, live_links, map_links, remap_links
from auto_orientation import orient_selection
import project_file
from project_recovery import Recovery, Snapshot
from plate_bar import PlateBar
from plate_editor import PlateEditor, LOCKED_EDITS, PLATE_COMMANDS
from virtual_plates import Plate, RaftLayoutChange, message_marks, offset_marks, remap_marks
import print_transfer
from build_plate import Part, LayoutCollision, arrange, check_layout, combined, place_pasted, ranges, remap_contacts, selected_members, transform_group, placement_tool, resize_selection, position_hole, read_model, export_stl, split_objects, set_instances, merge_objects, STEP_DETAILS, CAD_FORMATS, MODEL_FORMATS
from layer_preview import LayerPreview
from stack_dialog import StackDialog
from window_chrome import WindowChrome
from layer_navigation import LayerNavigation
from layer_controls import LayerControls
from mask_view import MaskFrame, MaskView
from prepare_sidebar import PrepareSidebar
from prepare_scene import PrepareScene
from scene_input import SceneInput
from scene_toolbar import SceneToolbar
from printer_picker import pick_printer
from resin_picker import pick_resin
from profile_picker import pick_print
from build_plate import checked_part_settings, export_mesh_stl, placed_cavity_blocks


BEDS = {key: m["bed"] for key, m in resin.MACHINES.items()}



@dataclass
class GroupState:
    parts: list
    selected: list


@dataclass
class ContactModeChange:
    plate: tuple
    mode: str


class DesktopEditor(PlateEditor, resin.ResinEditor):
    def __init__(self, window, view, initial_paths=(), step_detail=None, preferences=None):
        self.window = window
        self.view = view
        self.preferences = app_dialogs.read_preferences() if preferences is None else preferences
        self.scene_toolbar = SceneToolbar(view)
        self.prepare_sidebar = PrepareSidebar(view)
        self.layer_navigation = LayerNavigation(view)
        self.layer_controls = LayerControls(view)
        self.mask_view = MaskView(self.layer_controls.buttons, self.layer_navigation)
        self.layer_controls.mask = self.mask_view
        self.mask_serials = count(1)
        self.pending_mask = None
        self.chrome = WindowChrome(window, view)
        self.chrome.set_theme(self.preferences["theme"])
        self.model = None
        self.parts = []
        self.printer = "mars5-ultra"
        self.selected = None
        self.clipboard = None
        self.group_numbers = count(1)
        self.init_plates()
        self.transfer_destinations = {}
        self.project_path = None
        self.project_generation = 0
        self.project_saving = False
        self.project_settings = None
        self.project_saved = Snapshot.capture(self.plates, 0, None)
        self.project_autosaved = None
        self.recovery = self.recovery_offer = None
        self.recovery_checked = self.recovery_writing = self.recovery_failed = False
        self.close_pending = self.close_approved = False
        self.close_timeout = None
        GLib.timeout_add_seconds(30, self.request_autosave)
        self.initial_paths = list(initial_paths)
        self.step_detail = step_detail or self.preferences["step_detail"]
        self.layer_preview = None
        self.stack_dialog = None
        self.mask_editor = None
        self.stack_preferences = {}
        self.external_preview_active = False
        self.closed = False
        from fleet_queue import Queue
        self.fleet = Queue(resin.STATE / "fleet")
        self.fleet_worker = None
        GLib.timeout_add_seconds(10, self.poll_fleet)
        self.world_buffers = {}
        self.world_tokens = {}
        self.face_worker = ThreadPoolExecutor(max_workers=1)
        self.face_job = None
        self.cad_preview_worker = CadPreviewWorker(GLib.idle_add)
        self.cad_preview_serial = None
        self.cad_preview_transfer = None
        self.edge_input_key = self.edge_input_mesh = self.edge_input_cancel = None

    def modeling_panel_key(self, _controller, key, _code, mods):
        if not self.scene_toolbar.model_active or self.scene_input.sequence:
            return False
        focus = self.window.get_focus()
        panel = self.scene_toolbar.model_panel
        if not focus or not (focus.is_ancestor(panel) or focus.is_ancestor(panel.outline)):
            return False
        if mods & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK |
                   Gdk.ModifierType.SUPER_MASK | Gdk.ModifierType.SHIFT_MASK):
            return False
        widget = focus
        while widget:
            if isinstance(widget, (Gtk.Editable, Gtk.TextView, Gtk.Popover, Gtk.DropDown)):
                return False
            widget = widget.get_parent()
        char = chr(Gdk.keyval_to_unicode(key)).lower()
        command = "Escape" if key == Gdk.KEY_Escape else {"l": "l", "д": "l", "c": "c", "с": "c"}.get(char)
        if not command or panel.stage not in ("sketch", "edge", "extrusion", "pattern"):
            return False
        if command in ("l", "c") and panel.stage != "sketch":
            return False
        payload = json.dumps(dict(key=command, native=True))
        self.view.evaluate_javascript("window.modelingShortcut?.("+payload+")", -1, None, None, None, None, None)
        return True

    def workspace(self):
        workspace = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.modeling_panel_key)
        workspace.add_controller(keys)
        split = app_dialogs.Adw.OverlaySplitView(
            vexpand=True, min_sidebar_width=320, max_sidebar_width=320,
            sidebar_width_unit=app_dialogs.Adw.LengthUnit.PX, pin_sidebar=True,
            enable_show_gesture=False)
        self.prepare_split = split
        self.prepare_sidebar_host = Gtk.Stack()
        self.prepare_sidebar_host.add_named(self.prepare_sidebar, "prepare")
        self.prepare_sidebar_host.add_named(self.scene_toolbar.model_panel.outline_host, "outline")
        split.set_sidebar(self.prepare_sidebar_host)
        self.outline_visible = False
        self.syncing_sidebar = False

        def outline_changed(visible):
            self.outline_visible = visible
            self.syncing_sidebar = True
            try:
                if visible:
                    split.set_min_sidebar_width(220)
                    split.set_max_sidebar_width(220)
                else:
                    split.set_max_sidebar_width(320)
                    split.set_min_sidebar_width(320)
                self.prepare_sidebar_host.set_visible_child_name("outline" if visible else "prepare")
                split.set_show_sidebar(visible or (not self.chrome.in_modeling and not self.chrome.in_preview and self.chrome.sidebar.get_active()))
            finally:
                self.syncing_sidebar = False

        self.scene_toolbar.outline_changed = outline_changed
        self.chrome.layout_changed = lambda width: self.scene_toolbar.set_wide(width >= 1100)
        self.chrome.inspector_handler = self.scene_toolbar.toggle_inspector
        self.scene_toolbar.inspector_changed = self.chrome.set_inspector_state

        def sidebar_toggled(widget, *_):
            # Reflect a narrow-window backdrop click or dismiss gesture in workspace state.
            if not self.syncing_sidebar and not widget.get_show_sidebar() and self.prepare_sidebar.get_visible() and not self.chrome.in_modeling and not self.chrome.in_preview:
                self.view.evaluate_javascript("setSidebarExpanded(false)", -1, None, None, None, None, None)

        split.connect("notify::show-sidebar", sidebar_toggled)
        scene = Gtk.Overlay(vexpand=True)
        self.prepare_scene = PrepareScene(self.view)
        scene.set_child(self.prepare_scene)
        self.view.set_background_color(Gdk.RGBA(red=0, green=0, blue=0, alpha=0))
        scene.add_overlay(self.view)
        scene.set_measure_overlay(self.view, True)
        self.scene_input = SceneInput(self.view)
        scene.add_overlay(self.scene_input)
        scene.add_overlay(self.scene_toolbar.camera)
        scene.add_overlay(self.scene_toolbar.panel)
        scene.add_overlay(self.scene_toolbar)
        scene.add_overlay(self.scene_toolbar.sketch)
        scene.connect("get-child-position", self.scene_toolbar.position_changed)
        scene_column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.plate_bar = PlateBar(self.view)
        scene_column.append(self.plate_bar)
        scene_column.append(scene)
        scene_column.append(self.chrome.empty_desk)
        model_split = app_dialogs.Adw.OverlaySplitView(
            vexpand=True, min_sidebar_width=294, max_sidebar_width=294,
            sidebar_width_unit=app_dialogs.Adw.LengthUnit.PX, pin_sidebar=True,
            sidebar_position=Gtk.PackType.END, enable_show_gesture=False,
            sidebar=self.scene_toolbar.model_panel, content=scene_column, show_sidebar=False)
        self.scene_toolbar.model_split = model_split

        def model_sidebar_toggled(widget, *_):
            if not self.scene_toolbar.updating and not widget.get_show_sidebar() and widget.get_collapsed():
                self.scene_toolbar.inspector_requested = False
                self.scene_toolbar.sync_inspector()

        model_split.connect("notify::show-sidebar", model_sidebar_toggled)
        model_split.connect("notify::collapsed", lambda *_: self.scene_toolbar.sync_inspector())
        split.set_content(model_split)

        # Use the actual workspace allocation, including when window decorations
        # or the side-by-side layout would otherwise keep the surface too wide.
        workspace_bin = app_dialogs.Adw.BreakpointBin(child=split, width_request=320, height_request=1)
        # On a narrow window the modeling panel overlays the canvas instead of
        # forcing both sidebars and the scene beyond the available width.
        model_narrow = app_dialogs.Adw.Breakpoint.new(app_dialogs.Adw.BreakpointCondition.parse("max-width: 950px"))
        model_narrow.add_setter(model_split, "collapsed", True)
        workspace_bin.add_breakpoint(model_narrow)
        # Only the last matching Adw breakpoint applies.
        narrow = app_dialogs.Adw.Breakpoint.new(app_dialogs.Adw.BreakpointCondition.parse("max-width: 649px"))
        narrow.add_setter(split, "collapsed", True)
        narrow.add_setter(model_split, "collapsed", True)
        workspace_bin.add_breakpoint(narrow)
        workspace.append(self.layer_controls)
        self.pages = Gtk.Stack(vexpand=True, hhomogeneous=False, vhomogeneous=False)
        self.pages.add_named(workspace_bin, "workspace")
        mask_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        mask_page.append(self.mask_view)
        mask_page.append(self.mask_view.legend)
        mask_page.append(self.mask_view.info)
        self.pages.add_named(mask_page, "mask")
        workspace.append(self.pages)
        dock = Gtk.Box(halign=Gtk.Align.CENTER, margin_top=5, visible=False)
        workspace.append(dock)

        def place_modeling_rail(docked):
            rail = self.scene_toolbar.sketch
            if docked:
                scene.remove_overlay(rail)
                dock.append(rail)
                rail.set_margin_bottom(6)
            else:
                dock.remove(rail)
                scene.add_overlay(rail)
            dock.set_visible(docked)

        self.scene_toolbar.dock_changed = place_modeling_rail
        workspace.append(self.layer_controls.charts)
        workspace.append(self.layer_controls.analysis)
        workspace.append(self.layer_navigation)
        workspace.append(self.layer_controls.status_bar)
        shell = app_dialogs.Adw.ToolbarView()
        shell.add_top_bar(self.chrome.bar)
        shell.set_content(workspace)
        return shell

    def list_models(self):
        return [[self.model_id, self.model[0]]] if self.model else []

    def read_instance(self, instance_id):
        if self.model is None or self.model_id != instance_id:
            raise ValueError("Выберите модель STL, OBJ, 3MF, STEP, IGES или 3DM.")
        return self.model

    def world_models(self):
        # Reuse the transformed mesh of each instance. Position and plate membership are metadata.
        previous = self.world_tokens
        tokens, buffers, rows = {}, {}, []
        for plate in self.plates:
            models = []
            for p in plate.parts if len(self.plates) > 1 else ():
                if p.hidden:
                    continue
                key = id(p.xyz), id(p.faces)
                token = tokens.get(key) or previous.get(key) or uuid4().hex
                tokens[key] = token
                if token not in buffers:
                    buffers[token] = self.world_buffers.get(token) or (
                        np.ascontiguousarray(p.xyz, dtype="<f4"), np.ascontiguousarray(p.faces, dtype="<u4"))
                vertices, faces = buffers[token]
                models.append(dict(token=token, vertices=vertices.nbytes, faces=faces.nbytes,
                                   center=[*p.xy, p.bottom + p.size[2]/2], size=p.size))
            rows.append(models)
        self.world_tokens, self.world_buffers = tokens, buffers
        return rows

    def post_message(self, payload, *, immediate=False):
        frame = None
        if "plates" in payload:
            payload["worldModels"] = self.world_models()
        if "layerImage" in payload:
            # The codec worker prepares immutable GTK textures. Only metadata crosses WebKit.
            try:
                frame = MaskFrame.decode(payload.pop("layerImage"), payload.pop("layerOriginal"))
            except (GLib.Error, ValueError) as exc:
                payload["layerError"] = str(exc)
        def deliver():
            if not self.closed:
                if frame is not None:
                    if not self.layer_preview or self.layer_preview.token != payload["layerToken"]:
                        return False
                    serial = next(self.mask_serials)
                    payload["layerFrame"] = serial
                    self.pending_mask = (payload["layerToken"], serial, frame, payload)
                if "stackExport" in payload and self.stack_dialog and self.stack_dialog.preview.token == payload["layerToken"]:
                    self.stack_dialog.set_busy(False, payload["text"])
                # Read history at delivery, after undo/redo has moved entries between stacks.
                history = self.plate_history()
                if history != getattr(self, "_posted_plate_history", None):
                    self._posted_plate_history = history
                    payload["plateHistory"] = history
                script = "window.liquidReceive(" + json.dumps(payload, ensure_ascii=True) + ")"
                self.view.evaluate_javascript(script, -1, None, None, None, None, None)
            return False
        if immediate:
            deliver()
        else:
            GLib.idle_add(deliver)

    def clear_layers(self):
        self.external_preview_active = False
        self.close_mask_editor()
        if self.layer_preview:
            self.pending_mask = None
            self.mask_view.clear()
            if self.stack_dialog:
                self.stack_dialog.destroy()
                self.stack_dialog = None
            self.layer_preview.close()
            self.layer_preview = None

    def close_mask_editor(self):
        if getattr(self, "mask_editor", None):
            self.mask_editor.dispose_editor()
            self.mask_editor = None

    def edit_layer_mask(self, message):
        preview = self.layer_preview
        if not preview or preview.token != message.get("layerToken"):
            return
        index = message.get("index")
        try:
            preview.validate_index(index)
            from mask_editor import MaskEditor

            def open_copy(path, edited_index):
                edited = LayerPreview(preview.codec, path, uuid4().hex, self.post_message, external=True)
                self.clear_layers()
                self.layer_preview = edited
                self.external_preview_active = True
                self.post_message({"externalOpened": True, "layerToken": edited.token,
                                   "startLayer": edited_index+1, "text": "Печатаемая копия сохранена: " + str(path)})
                threading.Thread(target=edited.load, daemon=True).start()

            if self.mask_editor is None:
                if message.get("cmd") == "edit_ctb_parameters":
                    from ctb_parameters import ParameterEditor
                    if preview.format != "ctb":
                        return
                    editor = ParameterEditor
                else:
                    editor = MaskEditor
                self.mask_editor = editor(self.window, preview, index, open_copy, self.close_mask_editor)
            self.mask_editor.present()
        except (OSError, ValueError) as exc:
            self.post_message({"text": str(exc)})

    def open_layer_file(self, message):
        dialog = Gtk.FileChooserDialog(title="Открыть готовую нарезку для просмотра", transient_for=self.window,
                                       action=Gtk.FileChooserAction.OPEN)
        dialog.add_buttons("Отмена", Gtk.ResponseType.CANCEL, "Открыть", Gtk.ResponseType.ACCEPT)
        filt = Gtk.FileFilter()
        filt.set_name("Готовая нарезка CTB, GOO, FDG")
        for ext in ("ctb", "goo", "fdg"):
            filt.add_pattern("*." + ext)
            filt.add_pattern("*." + ext.upper())
        dialog.add_filter(filt)
        def opened(response):
            if response != Gtk.ResponseType.ACCEPT:
                return
            try:
                path = Path(app_dialogs.local_path(dialog.get_file()))
                preview = LayerPreview(resin.APP / resin.ENGINE_NAME, path,
                                       message["layerToken"], self.post_message, external=True)
                self.clear_layers()
                self.layer_preview = preview
                self.external_preview_active = True
                self.post_message({"externalOpened": True, "layerToken": preview.token})
                threading.Thread(target=preview.load, daemon=True).start()
            except (OSError, ValueError, TypeError) as exc:
                self.post_message({"text": str(exc)})

        app_dialogs.present_dialog(dialog, opened)

    def poll_fleet(self):
        if self.closed:
            return False
        if (self.fleet.folder / "queue.sqlite").exists() and not (self.fleet_worker and self.fleet_worker.is_alive()):
            self.fleet_worker = threading.Thread(target=self.fleet.poll, daemon=True)
            self.fleet_worker.start()
        return True

    def transfer_print(self, message):
        if self.busy:
            return
        result = self.result
        def finish(text):
            self.busy = False
            self.post_message({"job": "upload", "done": True, "ready": bool(self.result), "text": text})

        if not result or result[1] != message.get("model"):
            finish("Нарежьте стол для выбранной модели принтера.")
            return
        output, model = result
        spec = resin.MACHINES[model]
        self.busy = True
        defaults = self.transfer_destinations.setdefault((model, message.get("profile")), {})

        def send(mode, destination, key, board_id=None):
            def report(text):
                self.post_message({"text": text})

            def transfer():
                try:
                    if mode == "fleet":
                        if self.result_target == "":
                            raise ValueError("Для индивидуальной карты экрана укажите IP в профиле принтера и повторите нарезку.")
                        self.fleet.enqueue(output, model, self.result_material, destination, self.result_target)
                        text = f"Задание добавлено в группу «{destination}»."
                    elif mode == "sdcp":
                        args = ["upload", output, destination, "--printer", model]
                        if board_id:
                            args.extend(["--board-id", board_id])
                        text = resin.run_job(args, report)
                    else:
                        resin.run_job(["verify-print", output, "--printer", model], report)
                        if mode == "octoprint":
                            text = print_transfer.octoprint_upload(output, destination, key, report)
                        else:
                            text = print_transfer.copy_to_folder(output, destination)
                    defaults["mode"] = mode
                    if board_id:
                        defaults["board"] = board_id
                    if mode in ("media", "share"):
                        defaults[mode] = destination
                    elif mode == "octoprint":
                        defaults["address"] = destination
                except Exception as exc:
                    text = "Не удалось передать файл. " + str(exc)
                finish(text)

            report("Проверка файла и передача…")
            threading.Thread(target=transfer, daemon=True).start()

        try:
            print_transfer.choose_destination(self.window, model, spec, message.get("ip"), defaults, send,
                                              lambda: finish("Отправка отменена."))
        except Exception as exc:
            finish(str(exc))

    def export_layer(self, message):
        preview = self.layer_preview
        if not preview or preview.token != message.get("layerToken"):
            return
        index = message.get("index")

        def export(destination):
            if self.layer_preview is not preview or preview.cancelled.is_set():
                return
            if destination:
                preview.export_png(index, destination)
            else:
                preview.send(layerExport="cancelled", index=index, text="Экспорт слоя отменён.")

        def error(exc):
            preview.send(layerExport="error", index=index, text=str(exc))

        try:
            preview.validate_index(index)
            name = f"{preview.path.stem}-layer-{index + 1:05d}.png"
            app_dialogs.save_file(self.window, "Сохранить исходный слой в PNG", name, "png", export, error)
        except (OSError, ValueError) as exc:
            error(exc)

    def show_stack_dialog(self, message):
        preview = self.layer_preview
        if not preview or not preview.layers or preview.token != message.get("layerToken"):
            return
        if self.stack_dialog is None:
            self.stack_dialog = StackDialog(self.window, preview, self.stack_preferences)
        self.stack_dialog.present()

    def selection(self, message):
        return selected_members(self.parts, message.get("selection", [message.get("part", self.selected)]))

    def snapshot(self, message):
        return (self.parts, [p.id for p in self.selection(message)],
                message.get("points", []), message.get("drains", []), message.get("supportLinks", []))

    @staticmethod
    def plate_model(parts):
        if not parts:
            return None, [0, 0]
        xyz, faces, center = combined(parts)
        name = parts[0].name if len(parts) == 1 else f"Plate-{len(parts)}"
        return (name, xyz, faces, resin.contact_file(name, xyz, faces)), center

    def update_plate(self, parts, selected, message, warning="", *, marks=None, history=True, result_text="", previous_mode=None, collisions=(), prepared=None, repair_request=None):
        if isinstance(selected, str):
            selected = [selected]
        selected = [p.id for p in selected_members(parts, selected or [])]
        if marks is None:
            contacts = remap_contacts(self.parts, parts, message.get("points", [])) if self.parts else None
            drains = remap_contacts(self.parts, parts, message.get("drains", []))
        else:
            contacts, drains, *restored_links = marks
        if marks is not None and restored_links:
            links, = restored_links
        else:
            links = remap_links(self.parts, parts, message.get("supportLinks", []))
        links = live_links(links, contacts or [])
        model, center = self.plate_model(parts) if prepared is None else prepared
        if history:
            entry = self.snapshot(message)
            self.undo_stack.append(ContactModeChange(entry, previous_mode) if previous_mode else entry)
            self.redo_stack.clear()
        self.cancel_cad_preview()
        self.release_edge_input()
        self.parts, self.model, self.plate_offset = parts, model, center
        if not hasattr(self, "plates"):
            self.plates, self.active_plate = [Plate("Стол 1")], 0
        plate = self.plates[self.active_plate]
        plate.parts, plate.selected, plate.marks = parts, selected, (contacts or [], drains, links)
        self.selected = selected[0] if len(selected) == 1 else None
        self.model_id = uuid4().hex
        self.result = self.scene = self.support_mesh = None
        self.shell_inspection = None
        self._drain_shells = {}
        self.clear_layers()
        rows = []
        from feature_editor import construction_origin
        vertex = 0
        for p, first, end in ranges(parts):
            rows.append(dict(id=p.id, group=p.group, name=p.name, instance=p.instance, size=p.size, baseSize=p.base_size, bottom=p.bottom, xy=p.xy, angles=p.angles, scale=p.scale, mirrored=p.mirrored,
                             first=first, end=end, vertex=vertex, vertexCount=len(p.xyz), settings=p.settings,
                             hidden=p.hidden, printEnabled=p.print_enabled, cutter=p.cutter))
            rows[-1]["cadOrigin"] = construction_origin(p, display_only=not p.history).tolist()
            if p.history:
                rows[-1]["features"] = p.history.steps
                rows[-1]["featureTip"] = p.history.tip
            vertex += len(p.xyz)
        payload = {"done": True, "models": self.list_models(), "parts": rows, "selected": self.selected, "selection": selected,
                   "plates": self.plate_state(), "plateOffset": center, "carryPoints": contacts, "carryDrains": drains, "carrySupportLinks": links, "layoutWarning": warning, "layoutResult": result_text, "collisions": collisions}
        if repair_request is not None:
            payload["repairApplyRequest"] = repair_request
        self.post_message(payload)

    def apply_groups(self, state):
        self.cancel_cad_preview()
        # Selection metadata shares the current mesh, support preview and sliced file.
        self.parts = self.plates[self.active_plate].parts = state.parts
        self.selected = state.selected[0] if len(state.selected) == 1 else None
        self.post_message({"groups": {p.id: p.group for p in self.parts if p.group is not None},
                           "selection": state.selected})

    def release_edge_input(self):
        if cancel := getattr(self, "edge_input_cancel", None):
            cancel.set()
        self.edge_input_key = self.edge_input_mesh = self.edge_input_cancel = None

    def request_edge_input(self, message):
        from feature_editor import edge_feature_input

        request, token = message.get("request"), message.get("token")
        part_id, index = message.get("part"), message.get("index")
        reply = dict(request=request, token=token, part=part_id, index=index)
        part = next((p for p in self.parts if p.id == part_id and not p.hidden), None)
        if (type(request) is not int or type(index) is not int or not self.scene or self.scene[0] != token
                or part is None or self.busy or self.plates[self.active_plate].locked):
            self.post_message({"edgeFeatureInput": dict(reply, error="Исходная форма недоступна. Выберите деталь ещё раз.")})
            return
        self.release_edge_input()
        self.edge_input_key = (token, part_id, index, request)
        cancel = self.edge_input_cancel = threading.Event()

        def deliver(mesh, data):
            if not self.closed and self.edge_input_cancel is cancel and self.scene and self.scene[0] == token:
                self.edge_input_mesh = mesh
                self.post_message({"edgeFeatureInput": {**reply, **data}})
            return False

        def calculate():
            try:
                mesh, data = edge_feature_input(part, index, cancel)
            except Exception as exc:
                mesh, data = None, {"error": str(exc)}
            if not cancel.is_set():
                GLib.idle_add(deliver, mesh, data)

        self.face_worker.submit(calculate)

    def request_faces(self, message):
        request = message["faceRequest"]
        part = next((p for p in self.parts if p.id == message["part"]), None)
        if self.face_job:
            self.face_job.cancel()

        def calculate():
            try:
                if part is None:
                    raise ValueError("Выберите деталь на столе.")
                result = subprocess.run([str(resin.APP / resin.ENGINE_NAME), "place-faces"],
                                        input=part.xyz.tobytes(), capture_output=True, check=True)
                planes = json.loads(result.stdout)
                self.post_message({"faceRequest": request, "planes": planes})
            except (ValueError, OSError, subprocess.CalledProcessError):
                self.post_message({"faceRequest": request, "faceError": "Не удалось рассчитать площадки детали."})

        self.face_job = self.face_worker.submit(calculate)

    def inspect_geometry(self, message):
        cmd = message["cmd"]
        scene = self.scene
        if not scene or scene[0] != message.get("token"):
            raise ValueError("Геометрия изменилась. Повторите проверку.")
        parts = self.parts
        request = message.get("geometryRequest")
        selection = set(message.get("selection", []))
        selected = next(((p, start) for p, start, _ in ranges(parts) if p.id in selection), None)
        shell_action = cmd in ("inspect_shells", "show_shell") or cmd == "edit_faces" and "shell" in message
        if shell_action:
            if selected is None or len(selection) != 1 or selected[0].hidden:
                raise ValueError("Выберите одну видимую модель.")
            if type(message.get("shellRequest")) is not int:
                raise ValueError("Откройте список оболочек.")
        if cmd == "show_shell" or cmd == "edit_faces" and shell_action:
            faces = geometry_diagnostics.shell_face_ids(
                self.shell_inspection, scene[0], selected[0].id,
                message.get("shellRequest"), message.get("shell"), selected[1])
            if cmd == "show_shell":
                import base64
                encoded = base64.b64encode(np.asarray(faces, dtype="<u4")).decode("ascii")
                self.post_message(dict(plateIdle=True, shellScene=scene[0], shellPart=selected[0].id,
                                       shellRequest=message["shellRequest"], shell=message["shell"], shellFaces=encoded))
                return
        if cmd == "edit_faces":
            if selected is None or len(selection) != 1:
                raise ValueError("Выберите одну модель.")
            if not shell_action:
                faces = message.get("faces")
            operation = "delete" if shell_action else message.get("operation")
            result, marks = geometry_diagnostics.edit_faces(
                parts, selected[0], faces, operation,
                message.get("points", []), message.get("drains", []), message.get("supportLinks", []))
            verb = "Удалено" if operation == "delete" else "Перевёрнуто"
            result_text = f"Удалена оболочка. Граней: {len(faces)}." if shell_action else f"{verb} граней: {len(set(faces))}."
            self.commit_layout(result, [selected[0].id], message, marks=marks, preserve_floor=True,
                               result_text=result_text)
            return
        self.busy = True

        def work():
            reply = {"geometryRequest": request, "geometryScene": scene[0]}
            inspection = None
            try:
                if cmd == "inspect_shells":
                    reply.update(shellRequest=message["shellRequest"], shellScene=scene[0], shellPart=selected[0].id)
                    components, reply["shellRows"] = geometry_diagnostics.inspect_shells(selected[0])
                    inspection = scene[0], selected[0].id, message["shellRequest"], components
                elif cmd == "inspect_faces":
                    if selected is None or len(selection) != 1:
                        raise ValueError("Выберите одну модель.")
                    reply["faceIssues"] = geometry_diagnostics.repair_candidates(*selected)
                elif cmd == "inspect_thin_walls":
                    reply["wallRequest"] = message.get("wallRequest")
                    threshold = message.get("wallThreshold")
                    if type(threshold) not in (int, float) or not .05 <= threshold <= 20:
                        raise ValueError("Укажите порог толщины от 0,05 до 20 мм.")
                    reply["wallIssues"], reply["uncheckedWalls"] = geometry_diagnostics.thin_walls(
                        parts, *scene[2:4], threshold, set(message.get("visibleParts", [])))
                else:
                    reply["cavities"], reply["uncheckedCavities"] = geometry_diagnostics.inspect_cavities(
                        parts, *scene[2:4], message, resin, self.read_support_mesh)
            except Exception as exc:
                reply["shellError" if shell_action else "geometryError"] = str(exc)
            GLib.idle_add(finish, reply, inspection)

        def finish(reply, inspection):
            self.busy = False
            if self.closed:
                return False
            if inspection and self.scene and self.scene[0] == scene[0]:
                self.shell_inspection = inspection
            self.post_message(dict(reply, plateIdle=True))
            return False

        threading.Thread(target=work, daemon=True).start()

    def repair_triangle(self, message):
        scene, parts = self.scene, self.parts
        token, request = message.get("token"), message.get("triangleRequest")
        selected = self.selection(message)
        reply = dict(plateIdle=True, triangleRequest=request, triangleScene=token)
        if not scene or scene[0] != token:
            self.post_message(dict(reply, triangleError="Геометрия изменилась. Выберите рёбра заново."))
            return
        if len(selected) != 1 or selected[0].hidden:
            self.post_message(dict(reply, triangleError="Выберите одну видимую модель."))
            return
        part = selected[0]
        apply = message["cmd"] == "add_repair_triangle"
        self.busy = True

        def finish(triangle, error):
            self.busy = False
            if self.closed:
                return False
            if self.scene is not scene or self.parts is not parts:
                error = "Геометрия изменилась. Выберите рёбра заново."
            if error or not apply:
                self.post_message(dict(reply, triangleVertices=triangle, triangleError=error))
                return False
            result, marks = repair_triangle.append_triangle(
                parts, part, triangle, message.get("points", []), message.get("drains", []),
                message.get("supportLinks", []))
            try:
                self.commit_layout(result, [part.id], message, marks=marks, preserve_floor=True,
                                   result_text="Добавлен треугольник.")
            except ValueError as exc:
                self.post_message(dict(reply, triangleError=str(exc)))
            return False

        def work():
            try:
                triangle = repair_triangle.triangle_for_edges(part, message.get("edges"))
            except Exception as exc:
                GLib.idle_add(finish, None, str(exc))
            else:
                GLib.idle_add(finish, triangle, None)

        threading.Thread(target=work, daemon=True).start()

    def repair_models(self, message):
        request = message.get("repairApplyRequest")
        mode = message.get("repairMode", "auto")
        reply = {"plateIdle": True, "repairApplyRequest": request}
        selected = [p.id for p in self.selection(message)]
        if not selected:
            self.post_message({"plateIdle": True})
            return
        if "token" in message and (not self.scene or self.scene[0] != message["token"]):
            self.post_message(dict(reply, repairReport="Геометрия изменилась. Повторите ремонт."))
            return
        parts = self.parts
        self.busy = True

        def finish(result, error):
            self.busy = False
            if self.closed:
                return False
            try:
                if self.parts is not parts or ("token" in message and
                                               (not self.scene or self.scene[0] != message["token"])):
                    raise ValueError("Геометрия изменилась. Повторите ремонт.")
                if error:
                    raise ValueError(error)
                fixed, marks, changed, summary, edges = result
                if changed:
                    self.commit_layout(fixed, selected, message, marks=marks, preserve_floor=True,
                                       repair_request=request)
                self.post_message(dict(reply, repairReport=mesh_repair.describe(summary, changed, mode),
                                       repairEdges=edges, repairTotal=summary["open_edges"], repairModel=self.model_id))
            except Exception as exc:
                self.post_message(dict(reply, repairReport="Ошибка ремонта. " + str(exc)))
            return False

        def work():
            try:
                result = mesh_repair.repair_plate(resin.APP / resin.ENGINE_NAME, parts, set(selected),
                                                  message.get("points", []), message.get("drains", []),
                                                  links=message.get("supportLinks", []), mode=mode)
            except Exception as exc:
                GLib.idle_add(finish, None, str(exc))
            else:
                GLib.idle_add(finish, result, None)
        threading.Thread(target=work, daemon=True).start()

    def preview_repair(self, message):
        token = message.get("token")
        request = message.get("repairPreviewRequest")
        scene, parts = self.scene, self.parts

        def finish(text):
            self.busy = False
            if not self.closed:
                if self.scene is not scene or self.parts is not parts:
                    text = "Геометрия изменилась. Повторите проверку."
                self.post_message({"plateIdle": True, "repairPreview": text,
                                   "repairPreviewRequest": request, "repairPreviewScene": token})
            return False

        if not self.scene or self.scene[0] != token:
            finish("Геометрия изменилась. Повторите проверку.")
            return
        chosen = self.selection(message)
        if not chosen:
            finish("Выберите модели для проверки.")
            return

        def work():
            try:
                mode = message.get("repairMode", "auto")
                options = (dict(parts=parts, points=message.get("points", []), drains=message.get("drains", []),
                                links=message.get("supportLinks", [])) if mode == mesh_repair.COATED else {})
                text = mesh_repair.preview_repair(resin.APP / resin.ENGINE_NAME, chosen,
                                                  mode=mode, **options)
            except Exception as exc:
                text = "Ошибка предпросмотра ремонта. " + str(exc)
            GLib.idle_add(finish, text)

        self.busy = True
        threading.Thread(target=work, daemon=True).start()

    def detect_mesh_errors(self, message):
        token = message.get("token")
        request = message.get("meshErrorRequest")
        scene, parts = self.scene, self.parts
        reply = dict(plateIdle=True, meshErrorRequest=request, meshErrorScene=token)
        if not scene or scene[0] != token:
            self.post_message(dict(reply, meshError="Геометрия изменилась. Повторите проверку."))
            return
        chosen = self.selection(message)
        if not chosen:
            self.post_message(dict(reply, meshError="Выберите модели для проверки."))
            return

        def finish(result):
            self.busy = False
            if not self.closed:
                if self.scene is not scene or self.parts is not parts:
                    self.post_message(dict(reply, meshError="Геометрия изменилась. Повторите проверку."))
                else:
                    self.post_message(dict(reply, **result))
            return False

        def work():
            try:
                rows = mesh_repair.detect_errors(resin.APP / resin.ENGINE_NAME, chosen)
                result = {"meshErrors": rows}
            except Exception as exc:
                result = {"meshError": f"Ошибка диагностики сетки. {exc}"}
            GLib.idle_add(finish, result)

        self.busy = True
        threading.Thread(target=work, daemon=True).start()

    def cancel_cad_preview(self, request=None):
        if worker := getattr(self, "cad_preview_worker", None):
            worker.cancel(request)
        transfer = getattr(self, "cad_preview_transfer", None)
        if transfer is not None and (request is None or request == transfer[0]["request"]):
            self.cad_preview_transfer = None

    def request_cad_preview_chunk(self, message):
        transfer = self.cad_preview_transfer
        if transfer is None:
            return
        reply, scene, parts, active, buffers = transfer
        request = message.get("request")
        if (type(request) is not int or request != reply["request"] or message.get("token") != reply["token"]
                or self.scene is not scene or self.parts is not parts or self.active_plate != active):
            return
        stream, offset = message.get("stream"), message.get("offset")
        chunk = encode_preview_chunk(buffers, stream, offset)
        if chunk is None:
            self.cancel_cad_preview(request)
            result = {"error": "Некорректный диапазон сетки предпросмотра."}
        else:
            result = {"stream": stream, "offset": offset, "chunk": chunk}
        self.post_message({"cadPreviewChunk": {**reply, **result}}, immediate=True)

    def edge_edit_input(self, message):
        if "picks" not in message:
            return None
        request = message.get("inputRequest")
        key = (message.get("token"), message.get("part"), message.get("index"), request)
        if (type(request) is not int or key != getattr(self, "edge_input_key", None)
                or self.edge_input_mesh is None):
            raise ValueError("Исходная форма изменилась. Выберите рёбра ещё раз.")
        return self.edge_input_mesh

    def request_cad_preview(self, message):
        request, token = message.get("request"), message.get("token")
        scene = self.scene
        if type(request) is not int or request <= 0 or token != (scene[0] if scene else None):
            return
        parts, active = self.parts, self.active_plate
        key = (active, token)
        previous = getattr(self, "cad_preview_serial", None)
        if previous is not None and previous[:2] == key and request <= previous[2]:
            return
        self.cad_preview_serial = (*key, request)
        self.cancel_cad_preview()
        action, part_id = message.get("action"), message.get("part")
        reply = dict(request=request, token=token, part=part_id)

        def deliver(result):
            if (not self.closed and self.scene is scene and self.parts is parts and self.active_plate == active
                    and not self.plates[active].locked):
                buffers = result.pop("buffers", None)
                if buffers is not None:
                    self.cad_preview_transfer = (reply, scene, parts, active, buffers)
                self.post_message({"cadPreview": {**reply, **result}}, immediate=True)

        try:
            if self.busy or self.plates[active].locked or (not scene and parts):
                raise ValueError("Предпросмотр недоступен. Дождитесь загрузки сцены или разблокируйте стол.")
            if action not in (*CAD_ACTIONS, *AUX_ACTIONS):
                raise ValueError("Эта операция не поддерживает предпросмотр.")
            feature = message.get("feature")
            creating = (action == "cad_extrude" and message.get("index") is None
                        and isinstance(feature, dict) and feature.get("operation") == "new")
            if action in AUX_ACTIONS:
                ids = message.get("selection", [])
                known = {part.id: part for part in parts}
                if (not isinstance(ids, list) or not all(isinstance(item, str) and item in known for item in ids)
                        or len(ids) != len(set(ids))):
                    raise ValueError("Выделение изменилось. Снова выберите детали.")
                selection = [known[item] for item in ids]
            else:
                selection = [] if creating else self.selection(message)
                if (creating and part_id is not None or not creating and
                        (len(selection) != 1 or selection[0].hidden or selection[0].id != part_id)):
                    raise ValueError("Снова выберите одну видимую деталь.")
            input_mesh = self.edge_edit_input(message) if action == "edit_edge_feature" else None
        except (ValueError, TypeError) as exc:
            self.post_message({"cadPreview": {**reply, "error": str(exc)}}, immediate=True)
            return
        bed, xy = BEDS[self.printer], tuple(getattr(self, "plate_offset", (0, 0)))
        self.cad_preview_worker.submit(
            request, lambda cancel: calculate_preview(action, parts, selection, message, bed, xy, cancel, input_mesh),
            deliver)

    def edit_solid(self, message):
        from mesh_boolean import OPERATIONS, boolean_plate
        from solid_engine import check_cancelled

        self.cancel_cad_preview()
        selection = self.selection(message)
        parts = self.parts
        cmd = message["cmd"]
        is_primitive = cmd == "add_primitive"
        is_text = cmd == "surface_text"
        operation = message.get("operation", "separate" if is_primitive else None)
        if cmd in (*EXTRUSION_ACTIONS, "edit_edge_feature", "set_feature_tip", "remove_feature") and (self.scene[0] if self.scene else None) != message.get("token"):
            self.post_message({"plateIdle": True, "text": "Сцена изменилась. Выберите деталь ещё раз."})
            return
        try:
            input_mesh = self.edge_edit_input(message) if cmd == "edit_edge_feature" else None
        except ValueError as exc:
            self.post_message({"plateIdle": True, "text": str(exc)})
            return
        if is_text and (len(selection) != 1 or not self.scene or self.scene[0] != message.get("token")):
            self.post_message({"plateIdle": True, "text": "Снова выберите площадку одной модели."})
            return
        if cmd == "finish_edge" and (len(selection) != 1 or selection[0].id != message.get("part")
                                     or selection[0].hidden or not self.scene or self.scene[0] != message.get("token")):
            self.post_message({"plateIdle": True, "text": "Снова выберите ребро видимой модели."})
            return
        if is_primitive and operation != "separate":
            if operation not in (*OPERATIONS, "cutter"):
                self.post_message({"plateIdle": True, "text": "Выберите действие с примитивом."})
                return
            if len(selection) != 1:
                self.post_message({"plateIdle": True, "text": "Выберите одну модель для действия с примитивом."})
                return
        points, drains = message.get("points", []), message.get("drains", [])
        links = message.get("supportLinks", [])
        bed = BEDS[self.printer] if is_primitive and operation == "separate" else None
        cancel = self.solid_cancel = threading.Event()
        self.busy = True

        def finish(result, error):
            self.solid_cancel = None
            self.busy = False
            if self.closed:
                return False
            try:
                check_cancelled(cancel)
                if error:
                    raise ValueError(error)
                edited, ids, marks = result
                self.commit_layout(edited, ids, message, marks=marks, preserve_floor=bed is None)
            except Exception as exc:
                self.post_message({"plateIdle": True, "text": str(exc)})
            return False

        def work():
            try:
                if is_text:
                    from surface_text import text_plate
                    result = text_plate(parts, selection[0], message.get("mark"), message.get("spec", {}), points, drains, links)
                elif cmd in CAD_ACTIONS:
                    result = run_cad_edit(cmd, parts, selection, message, cancel, input_mesh)
                elif cmd == "set_feature_tip":
                    from feature_editor import set_feature_tip
                    result = set_feature_tip(parts, selection, message, cancel)
                elif cmd == "remove_feature":
                    from feature_editor import remove_feature
                    result = remove_feature(parts, selection, message, cancel)
                elif is_primitive:
                    from cad_aux_preview import edit_primitive
                    result = edit_primitive(parts, selection, message, bed, points, drains, links, cancel)
                else:
                    result = boolean_plate(parts, selection, operation, message.get("base"), points, drains, links, cancel=cancel)
            except Exception as exc:
                GLib.idle_add(finish, None, str(exc))
            else:
                GLib.idle_add(finish, result, None)
        threading.Thread(target=work, daemon=True).start()

    def prepare_batch(self, message):
        from batch_prepare import prepare_parts
        self.remember_plate(message)
        options = message["options"]
        support_job = message.get("supportJob")
        bed = self.layout_bed(BEDS[self.printer], support_job)
        scope = options.get("batchScope", "active")
        if scope not in ("active", "all"):
            raise ValueError("Выберите столы для подготовки.")
        indices = [i for i, plate in enumerate(self.plates)
                   if (scope == "all" or i == self.active_plate) and not plate.locked
                   and any(p.print_enabled for p in plate.parts)]
        if not indices:
            raise ValueError("На выбранных незаблокированных столах нет моделей для печати.")
        packing = options if options.get("batchAngleZ") is None else {**options, "layoutRotate": 0}
        cancel = self.batch_cancel = threading.Event()
        self.busy = True

        def finish(results, errors):
            self.busy = False
            if self.closed:
                return False
            if cancel.is_set() or not results:
                self.batch_cancel = None
                self.post_message({"plateIdle": True, "batchDone": True,
                                   "text": "Подготовка партии отменена." if cancel.is_set() else " · ".join(errors)})
                return False
            targets = []
            for index, layouts in results.items():
                plate = self.plates[index]
                source, marks, selection = plate.parts, plate.marks, plate.selected
                previous = RaftLayoutChange((source, selection, *marks), plate.raft_overlap)
                overlap = previous.overlap
                if options.get("batchArrange") and support_job and support_job.get("raftStyle", "none") != "none":
                    overlap = bool(packing.get("layoutRaftOverlap"))
                try:
                    kept = [remap_marks(source, parts, marks) for parts in layouts]
                    if index == self.active_plate:
                        self.commit_layout(layouts[0], selection, message, marks=kept[0],
                                           preserve_floor=True, history=False)
                    else:
                        plate.parts, plate.marks = layouts[0], kept[0]
                        plate.selected = [p.id for p in plate.parts if p.id in selection]
                except Exception as exc:
                    errors.append(f"«{plate.name}»: {exc}")
                    continue

                targets.append(index)
                plate.raft_overlap = overlap
                changed = any(a is not b for a, b in zip(source, layouts[0])) or previous.overlap != overlap
                if len(layouts) > 1:
                    plate.undo.clear()
                    plate.redo.clear()
                elif changed:
                    plate.undo.append(previous)
                    plate.redo.clear()
                for parts, carried in zip(layouts[1:], kept[1:]):
                    targets.append(len(self.plates))
                    self.plates.append(Plate(self.next_plate_name(), parts, [p.id for p in parts if p.id in selection],
                                             carried, raft_overlap=overlap))
            if not targets:
                self.batch_cancel = None
                self.post_message({"plateIdle": True, "batchDone": True, "text": " · ".join(errors)})
                return False
            self.post_message({"batchPrepared": True, "batchModel": self.model_id, "batchReload": self.active_plate in targets, "batchTargets": targets,
                               "batchErrors": errors, "plates": self.plate_state()})
            return False

        def work():
            results, errors = {}, []
            for i in indices:
                if cancel.is_set():
                    break
                plate = self.plates[i]
                self.post_message({"text": f"Подготовка стола «{plate.name}»…"})
                try:
                    result = prepare_parts(plate.parts, bed, options, allow_overflow=True)
                    if options.get("batchArrange"):
                        result = self.pack_plates(result, bed, plate.marks, packing, support_job, cancel=cancel)
                    else:
                        result = [result]
                    results[i] = result
                except resin.JobCancelled:
                    break
                except Exception as exc:
                    errors.append(f"«{plate.name}»: {exc}")
            GLib.idle_add(finish, results, errors)
        threading.Thread(target=work, daemon=True).start()

    def auto_orient_models(self, message):
        selected = [p.id for p in self.selection(message)]
        if not selected:
            self.post_message({"plateIdle": True, "text": "Выберите модели для автоориентации."})
            return
        parts, bed = self.parts, BEDS[self.printer]
        self.busy = True

        def finish(result, error):
            self.busy = False
            if not self.closed:
                try:
                    if error:
                        self.post_message({"plateIdle": True, "text": error})
                    elif all(a is b for a, b in zip(parts, result)):
                        self.post_message({"plateIdle": True, "text": "Текущая ориентация подходит."})
                    else:
                        self.commit_layout(result, selected, message, preserve_floor=True)
                except Exception as exc:
                    self.post_message({"plateIdle": True, "text": str(exc)})
            return False

        def work():
            try:
                result = orient_selection(parts, selected, bed)
            except Exception as exc:
                GLib.idle_add(finish, None, str(exc))
            else:
                GLib.idle_add(finish, result, None)

        threading.Thread(target=work, daemon=True).start()

    def cut_model(self, message):
        from plane_cut import cut_plate

        chosen = self.selection(message)
        if len(chosen) != 1:
            self.post_message({"plateIdle": True, "text": "Для разреза выберите одну модель."})
            return
        part, = chosen
        parts, bed = self.parts, BEDS[self.printer]
        self.busy = True

        def finish(data, error):
            self.busy = False
            if self.closed:
                return False
            try:
                if error:
                    raise ValueError(error)
                result, ids, marks = data
                self.commit_layout(result, ids, message, marks=marks, preserve_floor=True)
            except Exception as exc:
                self.post_message({"plateIdle": True, "text": str(exc)})
            return False

        def work():
            try:
                data = cut_plate(parts, part, message["plane"], bed,
                                 message.get("points", []), message.get("drains", []))
            except Exception as exc:
                GLib.idle_add(finish, None, str(exc))
            else:
                GLib.idle_add(finish, data, None)
        threading.Thread(target=work, daemon=True).start()

    def choose_screen_gain(self, revision):
        dialog = Gtk.FileChooserDialog(title="Карта яркости экрана", transient_for=self.window,
                                       action=Gtk.FileChooserAction.OPEN)
        dialog.add_buttons("Отмена", Gtk.ResponseType.CANCEL, "Открыть", Gtk.ResponseType.ACCEPT)
        images = Gtk.FileFilter(name="Изображения PNG, JPEG, WebP, BMP")
        for mime in ("image/png", "image/jpeg", "image/webp", "image/bmp"):
            images.add_mime_type(mime)
        dialog.add_filter(images)

        def load(response):
            if response != Gtk.ResponseType.ACCEPT:
                return
            try:
                path = Path(app_dialogs.local_path(dialog.get_file()))
                if path.suffix.lower() not in (".png", ".jpeg", ".jpg", ".webp", ".bmp"):
                    raise ValueError("Выберите растровое изображение PNG, JPEG, WebP или BMP.")
                _format, width, height = GdkPixbuf.Pixbuf.get_file_info(str(path))
                if not width or not height:
                    raise ValueError("Не удалось определить размер изображения.")
                pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), min(64, width), min(64, height), True)
                raw = np.frombuffer(pix.get_pixels(), dtype=np.uint8)
                w, h, n = pix.get_width(), pix.get_height(), pix.get_n_channels()
                rgb = np.ndarray((h, w, n), dtype=np.uint8, buffer=raw, strides=(pix.get_rowstride(), n, 1))
                gray = rgb[:, :, :3] @ np.array([.2126, .7152, .0722])
                if n == 4:
                    alpha = rgb[:, :, 3] / 255
                    gray = gray*alpha + 255*(1-alpha)
                gain = np.clip(np.rint(gray/2.55), 1, 100).astype(int).tolist()
                self.post_message({"screenGainRevision": revision, "screenGainImage": gain})
            except (GLib.Error, OSError, ValueError) as exc:
                self.post_message({"screenGainRevision": revision,
                                   "screenGainError": f"Не удалось открыть карту яркости. {exc}"})
        app_dialogs.present_dialog(dialog, load)

    def edit_exact_layout(self, message):
        if (message["cmd"] == "position_hole" and "refs" in message and
                (not self.scene or self.scene[0] != message.get("token"))):
            self.post_message({"plateIdle": True, "text": "Рёбра изменились. Выберите их ещё раз."})
            return
        parts, bed = self.parts, BEDS[self.printer]
        ids = message.get("selection", [message.get("part", self.selected)])
        self.busy = True

        def finish(result, prepared, warning, collisions, error):
            self.busy = False
            if self.closed:
                return False
            try:
                if error is not None:
                    raise ValueError(error)
                if self.parts is not parts:
                    raise ValueError("Геометрия на столе изменилась. Снова выберите модели.")
                if result is parts:
                    self.post_message({"plateIdle": True})
                else:
                    selected = [p.id for p in selected_members(parts, ids)]
                    self.update_plate(result, selected, message, warning, collisions=collisions, prepared=prepared)
            except Exception as exc:
                self.post_message({"plateIdle": True, "text": str(exc)})
            return False

        def work():
            try:
                result = (resize_selection(parts, ids, message.get("dimensions"))
                          if message["cmd"] == "size_selection" else position_hole(parts, ids, message))
                prepared, warning, collisions = None, "", []
                if result is not parts:
                    prepared = self.plate_model(result)
                    warning, collisions = self.layout_warning(result, bed)
            except Exception as exc:
                GLib.idle_add(finish, None, None, "", [], str(exc))
            else:
                GLib.idle_add(finish, result, prepared, warning, collisions, None)

        threading.Thread(target=work, daemon=True).start()

    def edit_plate(self, message):
        cmd = message["cmd"]
        if cmd in ("size_selection", "position_hole"):
            self.edit_exact_layout(message)
            return
        parts = self.parts.copy()
        selection = self.selection(message)
        selected = [p.id for p in selection]
        if cmd in ("undo_plate", "redo_plate"):
            source, destination = self.undo_stack, self.redo_stack
            if cmd == "redo_plate":
                source, destination = destination, source
            if not source:
                self.post_message({"plateIdle": True})
                return
            if isinstance(source[-1], GroupState):
                previous = GroupState(self.parts, selected)
                self.apply_groups(source[-1])
            else:
                entry = source[-1]
                saved = entry.plate if isinstance(entry, ContactModeChange) else entry
                previous = self.snapshot(message)
                if isinstance(entry, RaftLayoutChange):
                    plate = self.plates[self.active_plate]
                    saved = entry.snapshot
                    previous = RaftLayoutChange(previous, plate.raft_overlap)
                    plate.raft_overlap = entry.overlap
                restored, ids, *marks = saved
                self.commit_layout(restored, ids, message, marks=marks, history=False, preserve_floor=True)
                if isinstance(entry, ContactModeChange):
                    previous = ContactModeChange(previous, message["supportMode"])
                    self.post_message({"restoreSupportMode": entry.mode})
            destination.append(previous)
            source.pop()
            return
        if cmd not in ("paste", "arrange", "add_primitive") and not selection:
            self.post_message({"plateIdle": True})
            return
        if cmd == "add_primitive":
            self.edit_solid(message)
            return
        if cmd in ("center_selection", "drop_selection", "fit_selection", "convert_units"):
            result = placement_tool(parts, selected, cmd, BEDS[self.printer], message.get("direction"))
            self.commit_layout(result, selected, message, preserve_floor=True)
            return
        if cmd == "reset_scale":
            original_scale = (100, 100, 100)
            resized = {p.id: p.transform(p.angles, original_scale, p.xy)
                       for p in selection if p.scale != original_scale}
            if not resized:
                self.post_message({"plateIdle": True})
                return
            result = [resized.get(p.id, p) for p in parts]
            self.commit_layout(result, selected, message, preserve_floor=True,
                               result_text="Масштаб выбранных моделей возвращён к 100 %.")
            return
        if cmd == "rename":
            if len(selection) != 1:
                raise ValueError("Выберите одну модель для переименования.")
            name = message.get("name")
            if not isinstance(name, str) or not name.strip() or len(name.strip()) > 200 or any(ord(c) < 32 for c in name):
                raise ValueError("Введите название модели: от 1 до 200 символов без управляющих знаков.")
            if selection[0].name == name.strip():
                self.post_message({"plateIdle": True})
                return
            self.update_plate([replace(p, name=name.strip()) if p.id == selected[0] else p for p in parts], selected, message)
            return
        if cmd == "part_settings":
            if self.scene is None or self.scene[0] != message.get("token"):
                raise ValueError("Геометрия на столе изменилась. Выберите модель ещё раз.")
            patch = message["settings"]
            if not isinstance(patch, dict):
                raise ValueError("Проверьте параметры выбранной модели.")
            updated = {p.id: checked_part_settings({k: v for k, v in (p.settings | patch).items() if v is not None})
                       for p in selection}
            for settings in updated.values():
                if not settings.get("cavityBlocks"):
                    settings.pop("cavityBlockFrame", None)
            changed = any(p.settings != updated[p.id] for p in selection)
            if changed:
                self.undo_stack.append(self.snapshot(message))
                self.redo_stack.clear()
                self.parts = self.plates[self.active_plate].parts = [
                    replace(p, settings=updated[p.id]) if p.id in updated else p for p in parts]
                self.result = self.support_mesh = None
                self.clear_layers()
            self.post_message({"plateIdle": True, "partSettings": updated, "settingsChanged": changed})
            return
        if cmd == "merge_objects":
            result, selected, marks = merge_objects(parts, set(selected), message.get("points", []),
                                                    message.get("drains", []), links=message.get("supportLinks", []))
            # Merging changes ownership, never absolute placement.
            self.update_plate(result, selected, message, marks=marks)
            return
        if cmd == "split_objects":
            result, ids, marks, changed = split_objects(parts, set(selected), message.get("points", []),
                                                        message.get("drains", []), links=message.get("supportLinks", []))
            if changed:
                self.commit_layout(result, ids, message, marks=marks)
            else:
                self.post_message({"plateIdle": True, "text": "В выбранных моделях нет отдельных оболочек."})
            return
        if cmd == "set_instances":
            if len(selection) != 1:
                raise ValueError("Выберите одну модель для изменения числа экземпляров.")
            p = selection[0]
            number = message.get("number")
            result, ids, marks = set_instances(parts, p, number, BEDS[self.printer],
                                               message.get("points", []), message.get("drains", []),
                                               links=message.get("supportLinks", []))
            if number == sum(q.instance == p.instance for q in parts):
                self.post_message({"plateIdle": True})
                return
            self.commit_layout(result, ids, message, marks=marks)
            return
        if cmd in ("group", "ungroup"):
            groups = {p.group for p in selection if p.group is not None}
            if cmd == "group":
                units = {p.group if p.group is not None else p.id for p in selection}
                if len(units) < 2:
                    self.post_message({"plateIdle": True})
                    return
                new_group = next(self.group_numbers)
            else:
                if not groups:
                    self.post_message({"plateIdle": True})
                    return
                new_group = None
            chosen = set(selected)
            updated = [replace(p, group=new_group) if p.id in chosen else p for p in parts]
            self.undo_stack.append(GroupState(self.parts, selected))
            self.redo_stack.clear()
            self.apply_groups(GroupState(updated, selected))
            return
        if cmd in ("copy", "cut", "duplicate"):
            copied = (selection, remap_contacts(parts, selection, message.get("points", [])),
                      remap_contacts(parts, selection, message.get("drains", [])),
                      remap_links(parts, selection, message.get("supportLinks", [])))
            if cmd == "copy":
                self.clipboard = copied
                self.post_message({"text": f"Скопировано моделей: {len(selection)}"})
                return
        if cmd in ("paste", "duplicate"):
            contents = self.clipboard if cmd == "paste" else copied
            if contents is None:
                self.post_message({"plateIdle": True, "text": "Буфер моделей пуст."})
                return
            originals, points, drains, *link_sets = contents
            new_groups = {g: next(self.group_numbers) for g in dict.fromkeys(p.group for p in originals)
                          if g is not None}
            copies = [replace(p, id=uuid4().hex, group=new_groups.get(p.group)) for p in originals]
            offset = sum(len(p.faces) for p in parts)
            if cmd == "paste":
                parts.extend(place_pasted(parts, copies, BEDS[self.printer]))
            else:
                parts = arrange(parts + copies, BEDS[self.printer])

            def append_marks(key, marks):
                return message.get(key, []) + [[face + offset, *values] for face, *values in marks]
            links = message.get("supportLinks", []) + map_links(link_sets[0] if link_sets else [],
                                                                lambda mark: [mark[0]+offset, *mark[1:]])
            self.commit_layout(parts, [p.id for p in copies], message,
                               marks=(append_marks("points", points), append_marks("drains", drains), links))
            return
        if cmd in ("remove", "cut"):
            first = next(i for i, p in enumerate(parts) if p.id in selected)
            parts = [p for p in parts if p.id not in selected]
            selected = [parts[min(first, len(parts) - 1)].id] if parts else []
        elif cmd == "group_transform":
            moved = transform_group(selection, message["translation"], message["angles"], message["scale"])
            by_id = {p.id: p for p in moved}
            parts = [by_id.get(p.id, p) for p in parts]
        elif cmd == "arrange":
            parts = arrange(parts, BEDS[self.printer])
        else:
            if len(selection) != 1:
                raise ValueError("Выберите одну модель для изменения положения.")
            p = selection[0]
            i = next(i for i, part in enumerate(parts) if part.id == p.id)
            if cmd == "orient":
                parts[i] = p.transform(message["angles"], message["scale"], message["xy"])
            elif cmd == "mirror":
                mirrored = p.mirror(message["axis"])
                if message.get("keepOriginal") is True:
                    bed = BEDS[self.printer]
                    copy = replace(mirrored, id=uuid4().hex, group=None)
                    try:
                        [copy] = place_pasted(parts, [copy], bed)
                    except ValueError as exc:
                        raise ValueError("На столе нет места для зеркальной копии.") from exc
                    check_layout([copy], bed)
                    original_marks = message_marks(message)
                    copied_marks = remap_marks(parts, [mirrored], original_marks)
                    copied_marks = offset_marks(copied_marks, sum(len(part.faces) for part in parts))
                    marks = tuple(original + added for original, added in zip(original_marks, copied_marks))
                    if len(marks[2]) > MAX_LINKS:
                        raise ValueError(f"Зеркальная копия превысит предел в {MAX_LINKS} ручных связей.")
                    self.commit_layout(parts + [copy], [copy.id], message, marks=marks, preserve_floor=True)
                    return
                parts[i] = mirrored
            elif cmd == "place_face":
                parts[i] = replace(p.place_on_face(message["normal"]), bottom=0.)
            elif cmd == "align_faces":
                if not self.scene or self.scene[0] != message.get("token"):
                    raise ValueError("Стол изменился. Выберите грани снова.")
                reference = next((part for part in parts if part.id == message.get("reference")
                                  and part.id != p.id and not part.hidden), None)
                if p.hidden or reference is None:
                    raise ValueError("Выберите две разные видимые модели.")
                parts[i] = p.align_normal(p.face_normal(message.get("sourceFace")),
                                          reference.face_normal(message.get("referenceFace")))
                if parts[i] is p:
                    self.post_message({"plateIdle": True, "text": "Грани уже направлены одинаково."})
                    return
                self.commit_layout(parts, selected, message, preserve_floor=True)
                return
        self.commit_layout(parts, selected, message)
        if cmd == "cut":
            self.clipboard = copied

    def commit_layout(self, parts, selected, message, *, preserve_floor=False, **options):
        if parts and not preserve_floor:
            # The slicer seats the lowest vertex. Keep the plate in that same frame
            # when an edit (e.g. cutting the bottom member) leaves every part elevated.
            floor = min(p.bottom for p in parts)
            if floor:
                parts = [replace(p, bottom=p.bottom-floor) for p in parts]
        warning, collisions = self.layout_warning(parts, BEDS[self.printer])
        self.update_plate(parts, selected, message, warning, collisions=collisions, **options)

    @staticmethod
    def layout_warning(parts, bed):
        try:
            check_layout([p for p in parts if p.print_enabled], bed, frame_parts=parts)
        except ValueError as exc:
            return str(exc), exc.regions if isinstance(exc, LayoutCollision) else []
        return "", []

    def save_model_file(self, message):
        selected = self.selection(message)
        def done(text):
            self.post_message({"dialogClosed": True, "plateIdle": True, "text": text})
        if len(selected) != 1:
            done("Выберите одну деталь для сохранения модели.")
            return
        part = selected[0]

        def chosen(destination):
            if not destination:
                done("Сохранение модели отменено.")
                return
            path = Path(destination)
            if path.suffix.lower() != ".liquidmodel":
                path = path.with_name(path.name + ".liquidmodel")
                if path.exists():
                    done(f"Файл {path.name} уже существует. Выберите его в диалоге для замены.")
                    return
            def write():
                from model_file import save
                try:
                    save(path, part)
                    text = f"Модель сохранена в {path.name}."
                except Exception as exc:
                    text = f"Ошибка сохранения модели. {exc}"
                finally:
                    self.busy = False
                done(text)
            self.busy = True
            threading.Thread(target=write, daemon=False).start()

        app_dialogs.save_file(self.window, "Сохранить редактируемую модель", Path(part.name).stem + ".liquidmodel",
                              "liquidmodel", chosen, lambda exc: done(str(exc)))

    def export_selected(self, message):
        selection = self.selection(message)

        def done(text):
            self.post_message({"plateIdle": True, "text": text})

        def error(exc):
            done("Ошибка экспорта. " + str(exc))

        if not selection:
            error("Выберите модели для экспорта.")
            return

        def choose(extension, contents):
            if not extension:
                done("Экспорт моделей отменён.")
                return
            if contents != "models" and message.get("settingsError"):
                error(message["settingsError"])
                return

            def export(destination):
                if not destination:
                    done("Экспорт моделей отменён.")
                    return

                def work():
                    from model_export import save
                    from build_plate import world_vertices
                    try:
                        if contents == "models":
                            mesh = trimesh.util.concatenate([
                                trimesh.Trimesh(world_vertices(part), part.faces, process=False) for part in selection
                            ])
                            paths = save(destination, extension, mesh)
                        elif contents == "each":
                            paths = self.export_each_prepared(message, selection, destination, extension)
                        else:
                            paths = self.export_prepared(
                                message, selection, destination, extension, contents == "separate")
                        text = "Сохранено: " + ", ".join(str(path) for path in paths)
                    except Exception as exc:
                        text = "Ошибка экспорта. " + str(exc)
                    finally:
                        self.busy = False
                    done(text)

                self.busy = True
                self.post_message({"text": "Подготовка геометрии к экспорту…"})
                threading.Thread(target=work, daemon=True).start()

            if contents == "each":
                app_dialogs.choose_folder(self.window, "Куда сохранить модели с опорами", export, error)
            else:
                name = Path(selection[0].name).stem if len(selection) == 1 else "selected"
                app_dialogs.save_file(self.window, "Сохранить выбранные модели", name + "." + extension, extension, export, error)

        app_dialogs.mesh_export_dialog(self.window, choose, supports_default=message.get("mode") != "none")

    def export_each_prepared(self, message, selected, destination, extension):
        selected = [part for part in selected if part.print_enabled]
        if not selected:
            raise ValueError("Выберите модели, включённые для печати.")
        folder = Path(destination)
        targets = [folder / f"{i:02}-{Path(part.name.replace(chr(92), '/')).stem[:120] or 'model'}.{extension}"
                   for i, part in enumerate(selected, 1)]
        if any(path.exists() for path in targets):
            raise FileExistsError("В папке уже есть файлы с такими именами. Выберите другую папку.")
        with TemporaryDirectory(dir=folder) as tmp:
            staged = []
            for part, target in zip(selected, targets):
                staged.extend(self.export_prepared(message, [part], Path(tmp)/target.name, extension, False))
            published = []
            try:
                for source, target in zip(staged, targets):
                    os.link(source, target)
                    published.append(target)
            except OSError:
                for path in published:
                    path.unlink()
                raise
        return targets

    def export_prepared(self, message, selected, destination, extension, separate):
        if not self.scene or message.get("token") != self.scene[0]:
            raise ValueError("Обновите модель в редакторе.")
        _, name, plate_xyz, plate_faces, _ = self.scene
        # Reuse the plate's coordinates exactly so a selected object stays in place.
        selected = [part for part in selected if part.print_enabled]
        if not selected:
            raise ValueError("Выберите модели, включённые для печати.")
        ids = {part.id for part in selected}
        floor = float("inf")
        vertices, faces = [], []
        vertex_start = selected_start = 0
        for part, first, end in ranges(self.parts):
            vertex_end = vertex_start + len(part.xyz)
            placed = plate_xyz[vertex_start:vertex_end]
            if part.print_enabled:
                floor = min(floor, float(placed[:, 2].min()))
            if part.id in ids:
                vertices.append(placed)
                faces.append(plate_faces[first:end] - vertex_start + selected_start)
                selected_start += len(part.xyz)
            vertex_start = vertex_end
        xyz = np.concatenate(vertices)
        faces = np.concatenate(faces)
        offset = self.plate_offset
        if message["mode"] != "none":
            floor -= float(message.get("elevation", 7))
        marks = remap_marks(self.parts, selected, message_marks(message))
        points, drains, links = marks
        updated = {**message, "points": points, "drains": drains, "supportLinks": links}
        if updated["mode"] == "manual" and not points:
            updated["mode"] = "none"
        updated = self.apply_raft_layout(updated, self.plates[self.active_plate], selected, marks)
        export = dict(destination=destination, format=extension, separate=separate, floor=floor)
        work, _, _ = self.slice_work(
            "export_prepared", updated, name, xyz, faces, tuple(len(p.faces) for p in selected),
            [p.settings for p in selected], offset, selected, False, export=export)
        return work(lambda text: self.post_message({"text": text}))

    def drain_plug(self, message):
        adding = message["cmd"] == "add_drain_plug"

        def error(exc):
            self.post_message({"plateIdle": True, "text": "Не удалось подготовить пробку: " + str(exc)})

        try:
            scene = self.scene
            holes = message["drains"]
            index = message["index"]
            if not scene or scene[0] != message["token"] or type(index) is not int or not 0 <= index < len(holes):
                raise ValueError("Выберите отверстие дренажа на столе.")
            xyz, faces = scene[2:4]
            counts = [len(part.faces) for part in self.parts]
            marker, = resin.drain_data(xyz, faces, [holes[index]], counts, message.get("drainGeometry"))
            owner = marker.get("part", 0)
            diameter, depth, quality = (float(message[key]) for key in ("diameter", "depth", "quality"))
            clearance = float(message.get("plugClearance", 0))
            close = float(message.get("close", 0))
            if not 0 <= clearance < diameter / 2:
                raise ValueError("Укажите зазор от нуля до значения меньше радиуса сливного отверстия.")
            wall = float(self.parts[owner].settings.get("hollow", message["wall"]))
            if not (.2 <= diameter <= 20 and .1 <= depth <= 50 and 0 <= quality <= 1
                    and (wall == 0 or .1 <= wall <= 20)):
                raise ValueError("Проверьте параметры отверстия и полости.")
            marker["part"] = 0
            start = sum(counts[:owner])
            local_faces = faces[start:start+counts[owner]]
            part = self.parts[owner]
            blocks = placed_cavity_blocks(part, part.settings.get("cavityBlocks", []))
            name = f"{Path(self.parts[owner].name).stem} — пробка {index+1}"
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            error(exc)
            return

        def add(vertices, triangles):
            if self.closed:
                return
            try:
                if self.scene is not scene:
                    raise ValueError("Стол изменился, запустите построение пробки ещё раз.")
                part = replace(Part.load(name, vertices, triangles.astype("<u4")), settings={"hollow": 0})
                part, = place_pasted(self.parts, [part], BEDS[self.printer])
                self.commit_layout(self.parts + [part], part.id, message, preserve_floor=True)
            except (ValueError, OSError) as exc:
                error(exc)

        def save(destination):
            if not adding and not destination:
                self.post_message({"plateIdle": True})
                return
            def work():
                try:
                    vertices, triangles = self.prepare_drain_part(
                        xyz, local_faces, [marker], 0, {}, wall, quality, diameter, depth,
                        None, False, plug=True, clearance=clearance, close=close, blocks=blocks)
                    if adding:
                        GLib.idle_add(add, vertices, triangles)
                    else:
                        export_mesh_stl(trimesh.Trimesh(vertices, triangles, process=False), destination)
                        self.post_message({"plateIdle": True, "text": "Пробка сохранена: " + destination})
                except Exception as exc:
                    error(exc)

            threading.Thread(target=work, daemon=True).start()

        if adding:
            save(None)
        else:
            app_dialogs.save_file(self.window, "Сохранить пробку дренажа в STL", name + ".stl", "stl", save, error)

    def bake_geometry(self, message):
        import surface_bake
        surface_bake.start(self, message)

    def choose_file(self, message):
        replacing = message["cmd"] == "replace_model"
        selection = self.selection(message) if replacing else []
        if replacing and len(selection) != 1:
            self.post_message({"dialogClosed": True, "text": "Выберите одну модель для замены."})
            return
        dialog = Gtk.FileChooserDialog(title="Заменить модель" if replacing else "Открыть модель", transient_for=self.window,
                                       action=Gtk.FileChooserAction.OPEN)
        dialog.set_select_multiple(not replacing)
        dialog.add_buttons("Отмена", Gtk.ResponseType.CANCEL, "Заменить" if replacing else "Открыть", Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.ACCEPT)
        filt = Gtk.FileFilter()
        filt.set_name("Модели STL, OBJ, 3MF, STEP, IGES и 3DM" if replacing else "Модели Liquid, STL, OBJ, 3MF, STEP, IGES и 3DM")
        if not replacing:
            filt.add_suffix("liquidmodel")
            filt.add_mime_type("application/x-liquid-slicer-model")
        filt.add_mime_type("model/stl")
        filt.add_mime_type("model/obj")
        filt.add_mime_type("model/step")
        filt.add_mime_type("model/3mf")
        for suffix in MODEL_FORMATS:
            for letters in product(*[(c, c.upper()) for c in suffix]):
                filt.add_pattern("*." + "".join(letters))
        dialog.add_filter(filt)
        dialog.add_choice("detail", "Детализация поверхностей CAD", list(STEP_DETAILS),
                          [label for label, _ in STEP_DETAILS.values()])
        dialog.set_choice("detail", self.step_detail)

        def opened(response):
            try:
                if response == Gtk.ResponseType.ACCEPT:
                    paths = [Path(app_dialogs.local_path(file)) for file in dialog.get_files()]
                    if paths:
                        if any(path.suffix.lower() in CAD_FORMATS for path in paths):
                            self.step_detail = dialog.get_choice("detail") or self.step_detail
                        if replacing:
                            self.replace_model(paths[0], selection[0], message)
                        else:
                            self.open_files(paths, message)
                        return
                self.post_message({"dialogClosed": True})
            except (ValueError, OSError) as exc:
                self.post_message({"dialogClosed": True, "text": str(exc)})

        app_dialogs.present_dialog(dialog, opened)

    def start_project(self):
        paths, self.initial_paths = self.initial_paths, []
        if len(paths) == 1 and paths[0].suffix.lower() == ".liquid":
            self.project_io(paths[0], {"cmd": "open_project"})
        elif any(p.suffix.lower() == ".liquid" for p in paths):
            self.post_message({"text": "Откройте один проект Liquid Slicer отдельно от моделей."})
        elif paths:
            self.open_files(paths, {})
        else:
            self.post_message({"models": self.list_models()})

    def offer_recovery(self):
        self.recovery_checked = True
        try:
            self.recovery_offer = Recovery.latest(resin.STATE / "project-recovery")
            if self.recovery_offer:
                saved = datetime.fromtimestamp(self.recovery_offer.path.stat().st_mtime)
        except OSError as exc:
            if self.recovery_offer:
                self.recovery_offer.release()
                self.recovery_offer = None
            self.post_message({"text": "Не удалось проверить аварийные копии. " + str(exc)})
        if not self.recovery_offer:
            self.start_project()
            return

        opening = bool(self.initial_paths)
        detail = f"Изменения от {saved:%d.%m.%Y %H:%M} откроются как отдельный проект."
        if opening:
            detail += " Выберите «Отложить», чтобы открыть переданные файлы и оставить копию на потом."
        dialog = Gtk.MessageDialog(transient_for=self.window, message_type=Gtk.MessageType.QUESTION,
                                   text="Восстановить несохранённый проект?", secondary_text=detail)
        cancel = dialog.add_button("Отложить", Gtk.ResponseType.CANCEL)
        discard = dialog.add_button("Удалить копию", Gtk.ResponseType.REJECT)
        discard.add_css_class("destructive-action")
        dialog.add_button("Восстановить", Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        cancel.grab_focus()

        def respond(response):
            if response == Gtk.ResponseType.ACCEPT:
                self.project_io(self.recovery_offer.path, {"cmd": "recover_project"})
            else:
                if response == Gtk.ResponseType.REJECT:
                    try:
                        self.recovery_offer.close()
                    except OSError as exc:
                        self.post_message({"text": "Не удалось удалить аварийную копию. " + str(exc)})
                        self.recovery_offer.release()
                else:
                    self.recovery_offer.release()
                self.recovery_offer = None
                self.start_project()

        app_dialogs.present_dialog(dialog, respond)

    def request_autosave(self):
        if self.closed:
            return False
        if not self.busy and not self.close_pending and self.recovery_checked and not self.recovery_offer:
            self.post_message({"projectSnapshot": self.project_generation})
        return True

    def project_snapshot(self, message):
        if message["generation"] != self.project_generation:
            return
        closing = message.get("closing")
        if closing and self.close_timeout is None:
            return
        if self.busy and not closing and message["cmd"] != "project_baseline":
            return
        config = None
        if message.get("settings"):
            try:
                config = project_file.settings(message["settings"])
            except (TypeError, ValueError):
                pass
            else:
                self.project_settings = config
        if message["cmd"] == "project_baseline":
            if config is not None:
                if self.project_saved is not None:
                    self.project_saved.settings = config
                if self.project_autosaved is not None:
                    self.project_autosaved.settings = config
            return
        token = self.scene[0] if self.scene else None
        if message.get("token") == token and (token is not None or not self.parts):
            self.remember_plate(message)
        elif not closing:
            return
        snapshot = Snapshot.capture(self.plates, self.active_plate, self.project_settings)
        if closing:
            points, drains, links = snapshot.plates[self.active_plate].marks
            self.confirm_project_close(snapshot if config is not None else None, not self.busy and config is not None,
                                       {**message, "points": points, "drains": drains, "supportLinks": links})
        else:
            self.autosave_project(snapshot)

    def clear_project_recovery(self):
        if self.recovery:
            try:
                self.recovery.clear()
            except OSError as exc:
                self.post_message({"text": "Не удалось удалить аварийную копию. " + str(exc)})
        self.project_autosaved = None

    def autosave_project(self, snapshot):
        if snapshot.matches(self.project_saved):
            if self.project_autosaved is not None or self.recovery_writing:
                self.clear_project_recovery()
            return
        if self.recovery_writing or snapshot.settings is None or snapshot.matches(self.project_autosaved):
            return
        # The first valid settings establish the baseline for a new empty workspace.
        if self.project_saved is not None and self.project_saved.settings is None:
            self.project_saved.settings = snapshot.settings
            if snapshot.matches(self.project_saved):
                return

        def finish(written, error):
            self.recovery_writing = False
            if self.closed or version != backup.version:
                return False
            if written:
                self.project_autosaved = snapshot
                self.recovery_failed = False
            elif not self.recovery_failed:
                self.recovery_failed = True
                self.post_message({"text": "Не удалось создать аварийную копию. Сохраните проект вручную. " + error})
            return False

        def work():
            try:
                written = backup.write(snapshot, version)
            except Exception as exc:
                GLib.idle_add(finish, False, str(exc))
            else:
                GLib.idle_add(finish, written, None)

        try:
            if self.recovery is None:
                self.recovery = Recovery.create(resin.STATE / "project-recovery")
        except OSError as exc:
            if not self.recovery_failed:
                self.recovery_failed = True
                self.post_message({"text": "Не удалось создать аварийную копию. Сохраните проект вручную. " + str(exc)})
            return
        backup, version = self.recovery, self.recovery.version
        self.recovery_writing = True
        threading.Thread(target=work, daemon=True).start()

    def request_project_close(self):
        if self.close_approved or self.recovery_offer and not self.busy:
            return False
        if self.project_saving or self.close_pending:
            return True
        self.close_pending = True
        self.post_message({"projectSnapshot": self.project_generation, "closing": True})

        def fallback():
            self.close_timeout = None
            self.confirm_project_close(None)
            return False

        self.close_timeout = GLib.timeout_add(1000, fallback)
        return True

    def confirm_project_close(self, snapshot, can_save=False, message=None):
        if self.close_timeout is not None:
            GLib.source_remove(self.close_timeout)
            self.close_timeout = None
        if snapshot is not None and snapshot.matches(self.project_saved):
            self.close_project_window()
            return
        title = "Сохранить изменения проекта?"
        if snapshot is None:
            title = "Закрыть проект?"
            detail = "Не удалось проверить несохранённые изменения."
        elif self.busy:
            detail = "Чтобы сохранить проект, продолжите работу и дождитесь завершения операции."
        elif not can_save:
            detail = "Проверьте параметры проекта и сохраните его из главного меню."
        else:
            detail = "Сохраните изменения перед выходом."
        dialog = Gtk.MessageDialog(transient_for=self.window, message_type=Gtk.MessageType.QUESTION,
                                   text=title, secondary_text=detail)
        dialog.add_button("Продолжить работу", Gtk.ResponseType.CANCEL)
        discard = dialog.add_button("Закрыть без сохранения", Gtk.ResponseType.REJECT)
        discard.add_css_class("destructive-action")
        if can_save:
            dialog.add_button("Сохранить…", Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)

        def respond(response):
            self.close_pending = False
            if response == Gtk.ResponseType.REJECT:
                self.close_project_window()
            elif response == Gtk.ResponseType.ACCEPT:
                self.choose_project({**message, "cmd": "save_project", "closeAfterSave": True})

        app_dialogs.present_dialog(dialog, respond)

    def close_project_window(self):
        self.close_approved = True
        self.window.close()

    def close(self, *_):
        if self.request_project_close():
            return True
        self.closed = True
        try:
            if self.recovery_offer:
                self.recovery_offer.release()
            if self.recovery:
                self.recovery.close()
        except OSError as exc:
            print(f"Не удалось удалить аварийную копию: {exc}", file=sys.stderr)
        for name in ("batch_cancel", "solid_cancel"):
            if cancel := getattr(self, name, None):
                cancel.set()
        self.release_edge_input()
        self.cancel_cad_preview()
        self.cad_preview_worker.close()
        self.face_worker.shutdown(wait=False, cancel_futures=True)
        self.clear_layers()
        return False

    def choose_project(self, message, destination=None):
        cmd = message["cmd"]
        supports = cmd in ("export_supports", "import_supports")
        selection = self.selection(message) if supports else []
        if supports and len(selection) != 1:
            self.post_message({"dialogClosed": True, "text": "Выберите одну модель для файла опор."})
            return
        extension = ".liquidsupports" if supports else ".liquid"
        saving = cmd not in ("open_project", "merge_project", "import_supports")
        title = {"export_supports": "Сохранить опоры модели", "import_supports": "Применить опоры к модели",
                 "merge_project": "Добавить столы из проекта", "open_project": "Открыть проект",
                 "save_selection_project": "Сохранить выделение как проект"}.get(cmd, "Сохранить проект")
        if message["cmd"] == "save_project" and self.project_path:
            self.project_io(self.project_path, message)
            return
        dialog = Gtk.FileChooserDialog(title=title,
                                       transient_for=self.window, action=Gtk.FileChooserAction.SAVE if saving else Gtk.FileChooserAction.OPEN)
        dialog.add_buttons("Отмена", Gtk.ResponseType.CANCEL, "Сохранить" if saving else "Открыть", Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.ACCEPT)
        filt = Gtk.FileFilter()
        if cmd == "import_supports":
            dialog.add_choice("shape", "Стойки и подложка всего стола", ["file", "current"],
                              ["Применить из файла", "Сохранить текущие"])
            dialog.set_choice("shape", "file" if len(self.parts) == 1 else "current")
        filt.set_name("Опоры модели (*.liquidsupports)" if supports else "Проекты Liquid Slicer (*.liquid)")
        filt.add_suffix(extension[1:])
        dialog.add_filter(filt)
        if saving:
            initial = destination or self.project_path
            if supports:
                dialog.set_current_name(destination.name if destination else Path(selection[0].name).stem + extension)
            elif cmd == "save_selection_project" and destination is None:
                selected = self.selection(message)
                label = Path(selected[0].name).stem if len(selected) == 1 else "Выделение"
                dialog.set_current_name(label + ".liquid")
            else:
                name = "Восстановленный проект.liquid" if self.project_saved is None else "Проект.liquid"
                dialog.set_current_name(initial.name if initial else name)
        folder = destination or self.project_path
        if folder:
            dialog.set_current_folder(Gio.File.new_for_path(str(folder.parent)))

        def chosen(response):
            if response != Gtk.ResponseType.ACCEPT:
                self.post_message({"dialogClosed": True})
                return
            try:
                path = Path(app_dialogs.local_path(dialog.get_file()))
                if saving and path.suffix.lower() != extension:
                    path = path.with_name(path.name + extension)
                    if path.exists():
                        self.choose_project(message, destination=path)
                        return
                if supports:
                    import support_file
                    part, = selection
                    points = message.get("points", []) + message.get("generatedPoints", [])
                    if saving:
                        support_file.save(path, self.parts, part, points, message.get("supportLinks", []),
                                          shape=message.get("shape"), model=self.printer)
                        self.post_message({"dialogClosed": True, "text": f"Опоры сохранены в {path.name}."})
                    else:
                        result, shape, marks = support_file.load(path, self.parts, part, (points, message.get("drains", []), message.get("supportLinks", [])), model=self.printer)
                        prior = message.get("supportMode")
                        self.commit_layout(result, part.id, message, preserve_floor=True, marks=marks,
                                           previous_mode=prior if prior in ("none", "auto") else None,
                                           result_text="Опоры и ориентация модели восстановлены из файла.")
                        self.post_message({"restoreSupportMode": "manual",
                                           "supportShape": shape if dialog.get_choice("shape") == "file" else None})
                else:
                    self.project_io(path, message)
            except (OSError, KeyError, TypeError, ValueError) as exc:
                self.post_message({"dialogClosed": True, "text": str(exc)})

        app_dialogs.present_dialog(dialog, chosen)

    def replace_model(self, path, old, message):
        from surface_transfer import replacement, replacement_marks

        parts, detail = self.parts, self.step_detail
        self.busy = True
        self.post_message({"loading": True, "text": "Перенос контактов и дренажа…"})

        def finish(result, error):
            self.busy = False
            if self.closed:
                return False
            if error:
                self.post_message({"done": True, "dialogClosed": True, "text": error})
            else:
                updated, marks, ((contacts, missing_contacts), (drains, missing_drains)) = result
                lost_links = len(message.get("supportLinks", [])) - len(live_links(marks[2], marks[0]))
                text = (f"Модель заменена. Контакты — перенесено {contacts}, снято {missing_contacts}. "
                        f"Дренаж — перенесено {drains}, снято {missing_drains}.")
                if lost_links:
                    text += f" Снято креплений — {lost_links}."
                promoted = bool(message.get("generatedPoints"))
                self.commit_layout(updated, old.id, message, marks=marks, preserve_floor=True, result_text=text,
                                   previous_mode="auto" if promoted else None)
                if promoted:
                    self.post_message({"restoreSupportMode": "manual"})
            return False

        def work():
            try:
                new = replacement(old, path.name, *read_model(path, step_detail=detail))
                updated = [new if p.id == old.id else p for p in parts]
                generated = message.get("generatedPoints", [])
                saved = message.get("points", [])
                sources = (saved + [p for p in generated if p not in saved], message.get("drains", []))
                marks, counts, anchor_map = replacement_marks(parts, updated, old, new, sources)
                marks.append(map_links(message.get("supportLinks", []), anchor_map))
                GLib.idle_add(finish, (updated, marks, counts), None)
            except Exception as exc:
                GLib.idle_add(finish, None, str(exc))

        threading.Thread(target=work, daemon=True).start()

    def find_symmetry_planes(self, message):
        from surface_transfer import symmetry_planes

        selection = self.selection(message)
        if len(selection) != 1:
            raise ValueError("Выберите одну модель для поиска плоскостей симметрии.")
        part, = selection
        self.busy = True
        self.post_message({"loading": True, "text": "Поиск плоскостей симметрии…"})

        def finish(planes, error):
            self.busy = False
            if self.closed:
                return False
            text = error or (f"Найдено плоскостей симметрии — {len(planes)}." if planes else
                             "Плоскости симметрии не найдены.")
            self.post_message({"done": True, "plateIdle": True, "text": text, "symmetryPlanes": planes,
                               "symmetryPart": part.id, "symmetryToken": message.get("token")})
            return False

        def work():
            try:
                GLib.idle_add(finish, symmetry_planes(part), None)
            except Exception as exc:
                GLib.idle_add(finish, [], str(exc))

        threading.Thread(target=work, daemon=True).start()

    def mirror_supports(self, message):
        from surface_transfer import mirror_marks

        selection = self.selection(message)
        if len(selection) != 1:
            raise ValueError("Выберите одну модель для зеркальной расстановки.")
        part, = selection
        parts = self.parts
        first = next(a for p, a, _ in ranges(parts) if p.id == part.id)
        self.busy = True
        self.post_message({"loading": True, "text": "Поиск зеркальных участков…"})
        generated = message.get("generatedPoints", [])
        existing = message.get("points", [])
        source = existing + [point for point in generated if point not in existing]

        def finish(result, error):
            self.busy = False
            if self.closed:
                return False
            if error:
                self.post_message({"done": True, "plateIdle": True, "text": error})
                return False
            points, links, (contacts, connections, missing) = result
            text = f"Добавлено зеркальных контактов — {contacts}, связей — {connections}. Без пары — {missing}."
            if contacts or connections:
                previous = message.get("supportMode")
                change = previous in ("none", "auto")
                self.commit_layout(parts, part.id, message, marks=(points, message.get("drains", []), links),
                                   preserve_floor=True, result_text=text, previous_mode=previous if change else None)
                if change:
                    self.post_message({"restoreSupportMode": "manual"})
            else:
                self.post_message({"done": True, "plateIdle": True, "text": text})
            return False

        def work():
            try:
                result = mirror_marks(part, first, message.get("plane", message.get("axis")), source, message.get("supportLinks", []))
                GLib.idle_add(finish, result, None)
            except Exception as exc:
                GLib.idle_add(finish, None, str(exc))

        threading.Thread(target=work, daemon=True).start()

    def project_io(self, path, message):
        cmd = message["cmd"]
        merging = cmd == "merge_project"
        subset = cmd == "save_selection_project"
        recovering = cmd == "recover_project"
        opening = cmd in ("open_project", "merge_project", "recover_project")
        if not opening or merging:
            current = self.remember_plate(message)
        if subset and self.project_path and path.exists() and self.project_path.exists() and path.samefile(self.project_path):
            raise ValueError("Выберите другое имя, чтобы сохранить выделение отдельно от открытого проекта.")
        if subset:
            export_plate = project_file.selected_plate(current, current.selected)
        snapshot = (None if opening else Snapshot.capture(
            [export_plate] if subset else self.plates, 0 if subset else self.active_plate,
            project_file.settings(message["settings"])))
        self.busy = True
        self.project_saving = not opening
        self.post_message({"loading": True, "text": "Восстановление проекта…" if recovering else
                           "Открытие проекта…" if opening else "Сохранение проекта…"})

        def finish(result, error, confirmed=False):
            self.project_saving = False
            if self.closed:
                return False
            try:
                if error:
                    raise ValueError(error)
                if opening:
                    loaded, active, config = result
                    if merging:
                        start = len(self.plates)
                        self.plates = project_file.append_plates(self.plates, loaded, self.group_numbers)
                        self.show_plate(start + active)
                        self.post_message({"done": True, "text": f"Добавлено столов: {len(loaded)}. Используются настройки текущего проекта."})
                        self.busy = False
                        return False
                    if (any(plate.parts for plate in self.plates) or self.project_autosaved) and not confirmed:
                        dialog = Gtk.MessageDialog(transient_for=self.window, modal=True, message_type=Gtk.MessageType.QUESTION,
                                                   text="Заменить текущий проект?", secondary_text="Откроется проект «" + path.name
                                                   + "». Несохранённые изменения текущего проекта будут потеряны.")
                        dialog.add_buttons("Отмена", Gtk.ResponseType.CANCEL, "Открыть проект", Gtk.ResponseType.ACCEPT)
                        dialog.set_default_response(Gtk.ResponseType.CANCEL)

                        def confirm(response):
                            if response == Gtk.ResponseType.ACCEPT:
                                finish(result, None, confirmed=True)
                            else:
                                self.busy = False
                                self.post_message({"done": True, "text": "Открытие проекта отменено."})

                        app_dialogs.present_dialog(dialog, confirm)
                        return False
                    self.printer = config["printer"]["model"]
                    self.plates = loaded
                    for plate in loaded:
                        plate.selected = [plate.parts[0].id] if plate.parts else []
                    self.show_plate(active)
                    self.group_numbers = count(1 + max((p.group or 0 for plate in loaded for p in plate.parts), default=0))
                    self.clipboard = None
                    self.project_settings = config
                    snapshot_loaded = Snapshot.capture(self.plates, self.active_plate, config)
                    self.project_generation += 1
                    self.clear_project_recovery()
                    if recovering:
                        self.initial_paths.clear()
                        self.recovery, self.recovery_offer = self.recovery_offer, None
                        self.project_saved = None
                        self.project_autosaved = snapshot_loaded
                    else:
                        self.project_saved = snapshot_loaded
                    self.post_message({"projectSettings": config, "projectBaseline": self.project_generation})
                if recovering:
                    self.project_path = None
                    self.window.set_title("Восстановленный проект — Liquid Slicer")
                    self.post_message({"done": True, "text": "Проект восстановлен. Сохраните его в отдельный файл."})
                else:
                    if not subset:
                        self.project_path = path
                        self.window.set_title(path.name + " — Liquid Slicer")
                    if not opening and not subset:
                        self.project_saved = snapshot
                        self.project_settings = snapshot.settings
                        self.clear_project_recovery()
                    self.post_message({"done": True, "text": ("Открыт проект «" if opening else "Проект сохранён: «") + path.name + "»."})
                    if message.get("closeAfterSave"):
                        self.close_project_window()
            except Exception as exc:
                self.post_message({"done": True, "text": "Ошибка проекта. " + str(exc)})
                if recovering and self.recovery_offer:
                    self.recovery_offer.release()
                    self.recovery_offer = None
                    self.busy = False
                    self.start_project()
                    return False
            self.busy = False
            return False

        def work():
            try:
                result = (project_file.load(path, with_plates=True) if opening else
                          snapshot.save(path))
                GLib.idle_add(finish, result, None)
            except Exception as exc:
                GLib.idle_add(finish, None, str(exc))
        # Finish an accepted save even if the user closes the window during compression.
        threading.Thread(target=work, daemon=opening).start()

    def open_files(self, paths, message):
        step_detail = getattr(self, "step_detail", "default")
        self.busy = True
        self.post_message({"loading": True, "text": "Загрузка моделей…"})
        existing, bed = self.parts, BEDS[self.printer]

        def finish(parts, selected, warning, prepared):
            self.busy = False
            if parts is None:
                self.post_message({"done": True, "text": warning})
            else:
                self.update_plate(parts, selected, message, warning, prepared=prepared)
            return False

        def load():
            try:
                from model_file import load as load_editable_model
                added = [load_editable_model(p) if p.suffix.lower() == ".liquidmodel" else
                         Part.load(p.name, *read_model(p, step_detail=step_detail)) for p in paths]
                parts, warning = existing + added, ""
                try:
                    parts = arrange(parts, bed)
                except ValueError as exc:
                    # Keep oversized imports editable so they can be scaled to fit.
                    warning = str(exc)
                prepared = self.plate_model(parts)
                GLib.idle_add(finish, parts, added[-1].id, warning, prepared)
            except Exception as exc:
                GLib.idle_add(finish, None, None, str(exc), None)
        threading.Thread(target=load, daemon=True).start()

    def manage_presets(self, m):
        cmd = m["cmd"]
        if cmd == "profiles":
            db = sla_profiles.load()
            selected = next((p for p in db["printers"] if p["name"] == db.get("selected_printers")), db["printers"][0])
            self.printer = selected["model"]
            self.post_message({"profiles": db, "machines": resin.MACHINES, "preferences": self.preferences})
            return
        if cmd == "pick_print":
            model = m["model"]
            pick_print(self.window, m["profiles"], resin.MACHINES[model]["name"],
                       lambda picked: self.post_message({"pickedPrint": {**picked, "model": model}}))
            return
        if cmd == "pick_resin":
            pick_resin(self.window, m["profiles"], m["current"], m["active"],
                       lambda picked: self.post_message({"pickedResin": picked}))
            return
        if cmd == "pick_printer":
            pick_printer(self.window, resin.read_profiles()["printers"], resin.MACHINES, m["current"],
                         lambda picked: self.post_message({"pickedPrinter": picked}))
            return
        if cmd == "choose_printer":
            self.printer = resin.choose_printer(m["name"])
            return
        kind = m["kind"]
        if cmd == "save" and kind == "printers":
            resin.save_profile(kind, m["data"])
            self.post_message({"profiles": sla_profiles.load(), "saved": kind, "text": "Профиль принтера сохранён."})
            return
        if cmd == "import_preset":
            dialog = Gtk.FileChooserDialog(title="Импорт SLA-профиля PrusaSlicer", transient_for=self.window,
                                           action=Gtk.FileChooserAction.OPEN)
            dialog.add_buttons("Отмена", Gtk.ResponseType.CANCEL, "Импортировать", Gtk.ResponseType.ACCEPT)
            filt = Gtk.FileFilter()
            filt.set_name("PrusaSlicer (*.ini)")
            filt.add_pattern("*.ini")
            dialog.add_filter(filt)
            def imported(response):
                if response != Gtk.ResponseType.ACCEPT:
                    return
                try:
                    db = sla_profiles.import_ini(app_dialogs.local_path(dialog.get_file()), kind, m.get("model"))
                    self.post_message({"profiles": db, "saved": kind, "presetModel": m.get("model"),
                                       "text": "Профиль импортирован.", "imported": True})
                except (ValueError, KeyError, OSError, configparser.Error) as exc:
                    self.post_message({"text": str(exc)})

            app_dialogs.present_dialog(dialog, imported)
            return
        elif cmd == "choose_preset":
            sla_profiles.update(kind, m.get("model"), m["name"], appearance=m.get("appearance"))
            return
        else:
            data = m["data"]
            db = sla_profiles.update(kind, data.get("model"), data["name"], data)
        self.post_message({"profiles": db, "saved": kind, "presetModel": m.get("model") or m.get("data", {}).get("model"),
                           "text": "Профиль сохранён.", "imported": False})

    def receive(self, manager, result):
        cmd = None
        try:
            message = json.loads(result.to_string())
            cmd = message["cmd"]
            if self.closed:
                return
            if cmd in ("project_baseline", "project_snapshot"):
                self.project_snapshot(message)
                return
            if cmd == "prepare_drains":
                self.prepare_drains(message)
                return
            if cmd == "release_drain_mesh":
                if self.drain_mesh and self.drain_mesh[0] == message["token"]:
                    self.drain_mesh = None
                return
            if cmd == "drain_chunk":
                mesh = self.drain_mesh
                if mesh and mesh[0] == message["token"]:
                    self.send_chunk(message, mesh[1:])
                return
            if cmd == "sketch_dimension_field":
                self.scene_input.dimension_field(message)
                return
            if cmd == "scene_tools":
                self.scene_toolbar.sync(message["state"])
                return
            if cmd == "prepare_sidebar":
                self.prepare_sidebar.sync(message)
                return
            if cmd == "mask_frame":
                pending = self.pending_mask
                if pending and pending[:2] == (message["token"], message["serial"]):
                    token, serial, frame, data = pending
                    self.pending_mask = None
                    self.mask_view.present_frame((token, data["index"], serial), frame, data["layerBounds"],
                                                 message.get("pitch"), data["difference"])
                    if self.layer_controls.get_visible() and self.layer_controls.token == token:
                        self.pages.set_visible_child_name("mask")
                return
            if cmd == "mask_overlay":
                if self.mask_view.matches(message["token"], message["serial"]):
                    self.mask_view.regions = message["regions"]
                    self.mask_view.edges = message["edges"]
                    self.mask_view.queue_draw()
                return
            if cmd == "mask_camera":
                if self.mask_view.matches(message["token"], message["serial"]):
                    if message.get("region"):
                        self.mask_view.frame_region(message["region"])
                    else:
                        self.mask_view.action("zoomFit")
                return
            if cmd == "layer_controls":
                self.layer_controls.sync(message)
                key = self.mask_view.key
                show = key and self.layer_controls.token == key[0] and self.layer_controls.mask_bar.get_visible()
                self.pages.set_visible_child_name("mask" if show else "workspace")
                return
            if cmd == "layer_navigation":
                self.layer_navigation.sync(message["state"])
                return
            if cmd == "plate_scene_chunk":
                buffers = self.world_buffers.get(message["token"])
                if buffers is not None:
                    self.send_chunk(message, buffers)
                return
            if cmd == "header":
                self.chrome.set_controls(message["state"])
                self.syncing_sidebar = True
                try:
                    self.prepare_split.set_show_sidebar(self.outline_visible or (message["state"]["page"] == "prepareTab" and bool(message["state"]["sidebarExpanded"])))
                finally:
                    self.syncing_sidebar = False
                self.plate_bar.sync(message["state"].get("plates"), self.chrome.in_preview)
                return
            if cmd == "edge_feature_input":
                self.request_edge_input(message)
                return
            if cmd == "cad_preview":
                self.request_cad_preview(message)
                return
            if cmd == "cad_preview_chunk":
                self.request_cad_preview_chunk(message)
                return
            if cmd == "cancel_cad_preview":
                request = message.get("request")
                if type(request) is int and request > 0:
                    self.cancel_cad_preview(request)
                return
            if cmd == "modeling_inspector_show":
                if self.scene_toolbar.model_active:
                    self.scene_toolbar.model_panel.show_fields()
                    self.scene_toolbar.toggle_inspector(True)
                    self.scene_toolbar.model_panel.focus_field(message.get("field"))
                return
            if cmd == "release_edge_input":
                if self.edge_input_key and self.edge_input_key[-1] == message.get("request"):
                    self.release_edge_input()
                return
            if cmd == "placement_planes":
                self.request_faces(message)
                return
            if cmd == "cancel_batch":
                if cancel := getattr(self, "batch_cancel", None):
                    cancel.set()
                return
            if self.busy:
                return
            if cmd == "plate_lock":
                self.cancel_cad_preview()
            if self.plates[self.active_plate].locked and cmd in LOCKED_EDITS:
                self.post_message({"plateIdle": True, "text": "Стол заблокирован. Снимите блокировку для редактирования."})
                return
            if "machine" in message:
                if message["machine"] not in BEDS:
                    raise ValueError("Неизвестный принтер.")
                self.printer = message["machine"]
            if cmd in ("profiles", "save", "import_preset", "choose_preset", "choose_printer", "pick_printer", "pick_resin", "pick_print"):
                try:
                    self.manage_presets(message)
                except (ValueError, KeyError, OSError, configparser.Error) as exc:
                    self.post_message({"text": str(exc)})
                return
            if cmd == "sketch_grid_preferences":
                enabled, size = message.get("enabled"), message.get("size")
                if type(enabled) is not bool or type(size) not in (int, float) or size not in (.1, .5, 1, 2, 5, 10):
                    raise ValueError("Проверьте параметры сетки эскиза.")
                self.preferences = app_dialogs.save_preferences(dict(sketchGridEnabled=enabled, sketchGridSize=float(size)))
                return
            if cmd == "preferences":
                def apply(changes):
                    if not changes:
                        return
                    try:
                        prefs = app_dialogs.save_preferences(changes)
                    except (OSError, ValueError) as exc:
                        self.post_message({"text": "Не удалось сохранить параметры. " + str(exc)})
                        return
                    if prefs["step_detail"] != self.preferences["step_detail"]:
                        self.step_detail = prefs["step_detail"]
                    self.preferences = prefs
                    self.chrome.set_theme(prefs["theme"])
                    self.post_message({"preferences": prefs})

                app_dialogs.preferences_dialog(self.window, self.preferences, apply)
                return
            if cmd == "open_screen_gain":
                self.choose_screen_gain(message["revision"])
            elif cmd == "fleet_queue":
                from fleet_dialog import manage
                manage(self.window, self.fleet, message.get("model"), message.get("resin"), message.get("ip"))
            elif cmd == "about":
                app_dialogs.about_dialog(self.window, resin.APP)
            elif cmd in PLATE_COMMANDS:
                try:
                    self.edit_virtual_plate(message)
                except ValueError as exc:
                    self.post_message({"plateIdle": True, "text": str(exc)})
            elif cmd == "arrange":
                self.arrange_virtual_plates(message)
            elif cmd == "slice_all":
                self.slice_all_plates(message)
            elif cmd == "remember_marks":
                if self.plates[self.active_plate].locked:
                    return
                if self.scene and self.scene[0] == message["token"]:
                    entry = self.snapshot(message)
                    if message.get("previousMode") in ("auto", "none"):
                        entry = ContactModeChange(entry, message["previousMode"])
                    self.undo_stack.append(entry)
                    self.redo_stack.clear()
                    self.post_message({"plateHistory": self.plate_history()})
            elif cmd == "plane_cut":
                self.cut_model(message)
            elif cmd == "repair":
                self.repair_models(message)
            elif cmd == "preview_repair":
                self.preview_repair(message)
            elif cmd == "detect_mesh_errors":
                self.detect_mesh_errors(message)
            elif cmd in ("preview_repair_triangle", "add_repair_triangle"):
                self.repair_triangle(message)
            elif cmd in ("inspect_faces", "edit_faces", "inspect_cavities", "inspect_thin_walls",
                         "inspect_shells", "show_shell"):
                try:
                    self.inspect_geometry(message)
                except ValueError as exc:
                    if "shellRequest" in message:
                        self.post_message(dict(plateIdle=True, shellRequest=message["shellRequest"],
                                               shellScene=message.get("token"), shellPart=message.get("part"),
                                               shellError=str(exc)))
                    else:
                        self.post_message({"plateIdle": True, "wallRequest": message.get("wallRequest"), "geometryError": str(exc)})
            elif cmd == "batch_prepare":
                self.prepare_batch(message)
            elif cmd == "auto_orient":
                self.auto_orient_models(message)
            elif cmd in ("boolean", "surface_text", "finish_edge", "cad_extrude", "cad_linear_pattern", "cad_circular_pattern", "edit_edge_feature", "set_feature_tip", "remove_feature"):
                self.edit_solid(message)
            elif cmd == "save_model_file":
                self.save_model_file(message)
            elif cmd == "export_selected":
                self.export_selected(message)
            elif cmd in ("export_drain_plug", "add_drain_plug"):
                self.drain_plug(message)
            elif cmd in ("bake_cavity", "bake_texture"):
                self.bake_geometry(message)
            elif cmd in ("open_project", "merge_project", "save_project", "save_project_as", "save_selection_project", "export_supports", "import_supports"):
                self.choose_project(message)
            elif cmd in ("open", "replace_model"):
                self.choose_file(message)
            elif cmd == "find_symmetry_planes":
                self.find_symmetry_planes(message)
            elif cmd == "mirror_supports":
                self.mirror_supports(message)
            elif cmd in ("group", "ungroup", "group_transform", "orient", "reset_scale", "mirror", "place_face", "align_faces", "duplicate", "remove",
                         "cut", "copy", "paste", "undo_plate", "redo_plate", "split_objects", "set_instances", "merge_objects", "rename", "add_primitive",
                         "center_selection", "drop_selection", "fit_selection", "convert_units", "size_selection", "position_hole", "part_settings"):
                try:
                    self.edit_plate(message)
                except ValueError as exc:
                    self.post_message({"plateIdle": True, "text": str(exc)})
            elif cmd == "models" and not self.recovery_checked:
                self.offer_recovery()
            elif cmd == "invalidate_slice":
                self.result = None
                self.clear_layers()
            elif cmd == "preview_source":
                self.external_preview_active = bool(message.get("external") and self.layer_preview and self.layer_preview.external)
            elif cmd == "upload" and self.external_preview_active:
                self.post_message({"done": True, "job": "upload", "ready": bool(self.result), "layerToken": self.layer_preview.token, "text": "Внешний файл открыт только для просмотра. Вернитесь в Подготовку для отправки своей нарезки."})
            elif cmd == "upload":
                self.transfer_print(message)
            elif cmd == "open_layer_file":
                self.open_layer_file(message)
            elif cmd == "open_layers":
                if not self.result:
                    self.post_message({"layerToken": message["layerToken"], "layerError": "Сначала нарежьте модели на столе."})
                    return
                self.clear_layers()
                self.layer_preview = LayerPreview(resin.APP / resin.ENGINE_NAME, self.result[0],
                                                  message["layerToken"], self.post_message)
                threading.Thread(target=self.layer_preview.load, daemon=True).start()
            elif cmd in ("scan_cups", "cancel_cups"):
                if self.layer_preview and self.layer_preview.token == message.get("layerToken"):
                    if cmd == "scan_cups":
                        self.layer_preview.scan_cups(all_checks=self.layer_preview.external)
                    else:
                        self.layer_preview.cancel_cups()
            elif cmd == "stack_dialog":
                self.show_stack_dialog(message)
            elif cmd in ("remove_layer_islands", "remove_selected_layer_island"):
                from island_cleanup import choose_island_cleanup
                choose_island_cleanup(self, message)
            elif cmd in ("edit_layer_mask","edit_ctb_parameters"):
                self.edit_layer_mask(message)
            elif cmd == "export_layer":
                self.export_layer(message)
            elif cmd == "layer":
                if self.layer_preview and self.layer_preview.token == message["layerToken"]:
                    try:
                        self.layer_preview.show(message["index"], message.get("difference") is True, message.get("threshold"))
                    except (ValueError, OSError) as exc:
                        self.post_message({"layerToken": message["layerToken"], "layerError": str(exc),
                                           "index": message.get("index"), "difference": message.get("difference") is True,
                                           "threshold": message.get("threshold")})
            else:
                if cmd in ("slice", "preview"):
                    check_layout([p for p in self.parts if p.print_enabled], BEDS[message["device"]["model"]], frame_parts=self.parts)
                    if cmd == "slice":
                        self.clear_layers()
                scene = self.scene
                self.on_message(message)
                if self.scene is not scene:
                    self.cancel_cad_preview()
        except Exception as exc:
            if cmd in ("batch_prepare", "slice_all") and getattr(self, "batch_cancel", None) is not None:
                self.batch_cancel = None
                self.post_message({"batchDone": True})
            reply = {"done": True, "job": cmd, "text": str(exc)}
            if isinstance(exc, LayoutCollision):
                reply["collisions"] = exc.regions
            self.post_message(reply)


def parse_import_arguments(argv, default_detail="default"):
    import argparse
    parser = argparse.ArgumentParser(description="Liquid Slicer — подготовка моделей к печати")
    parser.add_argument("--step-detail", choices=STEP_DETAILS, default=default_detail,
                        help="детализация поверхностей CAD (default сохраняет прежнее поведение)")
    parser.add_argument("paths", nargs="*", type=Path)
    return parser.parse_args(argv)


def main():
    prefs = app_dialogs.read_preferences()
    arguments = parse_import_arguments(sys.argv[1:], prefs["step_detail"])
    resin.OUTPUT.mkdir(parents=True, exist_ok=True)
    GLib.set_prgname("liquid-slicer")
    GLib.set_application_name("Liquid Slicer")
    # Keep the existing liquid-slicer.desktop identity on Wayland and X11.
    app = app_dialogs.Adw.Application(flags=Gio.ApplicationFlags.NON_UNIQUE)

    def activate(application):
        window = app_dialogs.Adw.ApplicationWindow(application=application, title="Liquid Slicer")
        window.set_default_size(1160, 800)
        window.set_icon_name("liquid-slicer")
        manager = WebKit.UserContentManager()
        view = WebKit.WebView(user_content_manager=manager)
        editor = DesktopEditor(window, view, arguments.paths, step_detail=arguments.step_detail, preferences=prefs)
        manager.connect("script-message-received::liquid", editor.receive)
        manager.register_script_message_handler("liquid", None)

        window.connect("close-request", editor.close)
        window.set_content(editor.workspace())
        window.present()
        view.grab_focus()
        view.load_html((resin.APP / "desktop.html").read_text(encoding="utf-8"), None)

    app.connect("activate", activate)
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())
