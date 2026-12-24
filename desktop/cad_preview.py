"""Calculate transient CAD geometry in the current scene's coordinate frame."""

from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import numpy as np

from solid_engine import check_cancelled


EXTRUSION_ACTIONS = ("cad_extrude", "cad_linear_pattern", "cad_circular_pattern")
CAD_ACTIONS = (*EXTRUSION_ACTIONS, "edit_edge_feature", "finish_edge")
AUX_ACTIONS = ("add_primitive", "boolean", "size_selection", "position_hole")
PREVIEW_CHUNK_BYTES = 384 * 1024


def run_cad_edit(action, parts, selection, message, cancel, input_mesh=None):
    if action in EXTRUSION_ACTIONS:
        from feature_editor import edit_extrusion
        return edit_extrusion(parts, selection, message, cancel)
    if action == "edit_edge_feature":
        from feature_editor import edit_edge_feature
        return edit_edge_feature(parts, selection, message, cancel, input_mesh=input_mesh)
    if action == "finish_edge":
        from edge_finish import edge_finish_plate
        return edge_finish_plate(
            parts, selection[0], message.get("face"), message.get("edge"),
            message.get("operation"), message.get("size"), message.get("points", []),
            message.get("drains", []), message.get("supportLinks", []),
            cancel=cancel, picks=message.get("picks"))
    raise ValueError("Эта операция не поддерживает предпросмотр.")


def scene_center(parts, xy):
    if not parts:
        return np.zeros(3, dtype="<f4")
    # combined() writes both coordinates and translations as float32. Its
    # midpoint is a 3D bounding-box centre, not the height of the table.
    low = np.inf
    high = -np.inf
    for part in parts:
        elevation = np.float32(part.bottom + part.size[2] / 2)
        low = min(low, part.xyz[:, 2].min() + elevation)
        high = max(high, part.xyz[:, 2].max() + elevation)
    return np.asarray([*xy, (low + high) / 2], dtype="<f4")


def calculate_preview(action, parts, selection, message, bed, xy, cancel, input_mesh=None):
    # Marks are independent of the CAD operation, and remapping only matters on
    # commit. Rebuilds return fresh Parts and read the original meshes in place.
    message = {**message, "points": [], "drains": [], "supportLinks": []}
    if action in AUX_ACTIONS:
        from cad_aux_preview import cad_aux_preview
        previews, replaced = cad_aux_preview(
            action, parts, [part.id for part in selection], message, bed, cancel)
        if not previews and not replaced:
            return dict(replacedIds=[], noChange=True)
    else:
        edited, ids, _ = run_cad_edit(action, parts, selection, message, cancel, input_mesh)
        previews = [part for part in edited if part.id in ids]
        replaced = [part.id for part in selection] if message.get("part") is not None else []
    check_cancelled(cancel)
    center = scene_center(parts, xy)
    vertices, faces, start = [], [], 0
    for part in previews:
        if part.hidden:
            continue
        check_cancelled(cancel)
        position = np.asarray([*part.xy, part.bottom + part.size[2] / 2], dtype="<f4")
        vertices.append(part.xyz + position - center)
        faces.append(part.faces + start)
        start += len(part.xyz)
    if not faces:
        raise ValueError("Операция не даёт видимой детали для предпросмотра.")
    visible_ids = {part.id for part in parts if not part.hidden}
    result = {"replacedIds": [part_id for part_id in replaced if part_id in visible_ids]}
    if action == "position_hole":
        result["cutterXY"] = list(previews[0].xy)
    buffers = (np.concatenate(vertices).astype("<f4", copy=False),
               np.concatenate(faces).astype("<u4", copy=False))
    if sum(buffer.nbytes for buffer in buffers) > PREVIEW_CHUNK_BYTES:
        return dict(result, vertices=buffers[0].nbytes, faces=buffers[1].nbytes, buffers=buffers)
    return dict(result, vertices=b64encode(buffers[0]).decode("ascii"), faces=b64encode(buffers[1]).decode("ascii"))


def encode_preview_chunk(buffers, stream, offset):
    if stream not in ("vertices", "faces") or type(offset) is not int:
        return None
    raw = memoryview(buffers[int(stream == "faces")]).cast("B")
    if not 0 <= offset < len(raw):
        return None
    return b64encode(raw[offset:offset + PREVIEW_CHUNK_BYTES]).decode("ascii")


class CadPreviewWorker:
    """Keep only the running calculation and the newest pending request."""
    def __init__(self, schedule):
        self.schedule = schedule
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cad-preview")
        self.job = None

    def cancel(self, request=None):
        if self.job is None or (request is not None and request != self.job[0]):
            return
        _, cancel, future = self.job
        self.job = None
        cancel.set()
        future.cancel()

    def submit(self, request, calculate, deliver):
        self.cancel()
        cancel = Event()

        def publish(result):
            if self.job is not None and self.job[1] is cancel:
                self.job = None
                deliver(result)
            return False

        def work():
            try:
                result = calculate(cancel)
            except Exception as exc:
                result = {"error": str(exc) or "Не удалось рассчитать предпросмотр."}
            if not cancel.is_set():
                self.schedule(publish, result)

        self.job = (request, cancel, self.executor.submit(work))

    def close(self):
        self.cancel()
        self.executor.shutdown(wait=False, cancel_futures=True)
