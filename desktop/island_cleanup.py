"""Save an independently printable copy with unsupported mask regions erased."""
import json
from pathlib import Path
import threading
from uuid import uuid4

from gi.repository import GLib

import app_dialogs
from layer_preview import LayerPreview


def choose_island_cleanup(editor, message):
    preview = editor.layer_preview
    if not preview or preview.token != message.get("layerToken") or len(preview.layers) < 2:
        return
    source = preview.path
    suffix = ".gktwo.ctb" if source.name.lower().endswith(".gktwo.ctb") else source.suffix
    selected = message.get("cmd") == "remove_selected_layer_island"
    signature = message.get("signature")
    active_index = message.get("index", 0)
    try:
        preview.validate_index(active_index)
        if selected and (
            active_index == 0 or not isinstance(signature, str) or len(signature) != 16
            or any(c not in "0123456789abcdef" for c in signature)
        ):
            raise ValueError("Выберите остров в списке проверки.")
    except ValueError as exc:
        editor.post_message({"text": str(exc)})
        return
    tag = f"without-island-layer-{active_index+1}" if selected else "without-islands"
    name = f"{source.name[:-len(suffix)]}-{tag}{suffix}"

    def save(destination):
        if not destination or editor.layer_preview is not preview or editor.busy:
            return
        path = Path(destination)
        if not path.suffix:
            path = path.with_suffix(suffix)
        if not path.name.lower().endswith(suffix.lower()) or path.exists() or path.is_symlink():
            editor.post_message({"text": "Укажите новое имя файла с тем же расширением."})
            return
        editor.busy = True
        action = "Удаление выбранного острова…" if selected else "Удаление островов во всех слоях…"
        editor.post_message({"islandRemoval": "running", "text": action})

        def finish(report, error):
            editor.busy = False
            if editor.closed:
                return False
            if error:
                editor.post_message({"islandRemoval": "done", "text": error})
                return False
            text = (f"Изменено слоёв: {report['changed_layers']} · Удалено пикселей: {report['removed_pixels']}."
                    if report["changed_layers"] else "Островов без опоры не найдено.")
            editor.post_message({"islandRemoval": "done", "text": f"{text} Копия сохранена: {path}"})
            if editor.layer_preview is preview:
                edited = LayerPreview(preview.codec, path, uuid4().hex, editor.post_message, external=True, model=preview.model)
                editor.clear_layers()
                editor.layer_preview = edited
                editor.external_preview_active = True
                editor.post_message({"externalOpened": True, "layerToken": edited.token, "startLayer": active_index+1})
                def reload_copy():
                    edited.load()
                    if selected and edited.layers:
                        edited.scan_cups(all_checks=True)
                threading.Thread(target=reload_copy, daemon=True).start()
            return False

        def work():
            try:
                args = ("remove-layer-island", str(active_index), signature) if selected else ("remove-layer-islands",)
                report = json.loads(preview.command(*args, str(path)))
                GLib.idle_add(finish, report, None)
            except (OSError, ValueError) as exc:
                GLib.idle_add(finish, None, str(exc) or "Удаление островов отменено.")
        threading.Thread(target=work, daemon=True).start()

    title = "Сохранить копию без выбранного острова" if selected else "Сохранить копию без островов"
    app_dialogs.save_file(editor.window, title, name, preview.format, save,
                          lambda exc: editor.post_message({"text": str(exc)}))
