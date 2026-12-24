"""Read the layer table once and decode a single selected mask in a worker."""
import json
import os
from pathlib import Path
import tempfile
import subprocess
import threading


LAYER_FORMATS = ("ctb", "goo", "fdg")

STACK_OPTIONS = {
    "max_size": (1024, 16, 4096),
    "delay_ms": (100, 10, 10000),
    "threshold": (128, 0, 255),
    "xy_step": (1, 1, 64),
}


class LayerPreview:
    def __init__(self, codec, path, token, post, external=False, *, model=None):
        self.model = model
        self.path, self.codec, self.token, self.post = path, codec, token, post
        self.format = path.suffix.lower().lstrip(".")
        if self.format not in LAYER_FORMATS:
            raise ValueError("Неизвестный формат слоёв.")
        self.cancelled = threading.Event()
        self.layers = []
        self.external = external
        self.export_lock = threading.Lock()
        self.export_cancelled = threading.Event()
        self.state_lock = threading.Lock()
        self.cup_lock = threading.Lock()
        self.cup_cancelled = threading.Event()

    def close(self):
        with self.state_lock:
            self.cancelled.set()
            self.cup_cancelled.set()

    def command(self, name, *args, cancel=None):
        from resin_editor import engine_env
        with subprocess.Popen([str(self.codec), name, str(self.path), *args], env=engine_env(self.model),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            while not self.cancelled.is_set() and not (cancel and cancel.is_set()):
                try:
                    out, err = proc.communicate(timeout=.25)
                    if proc.returncode:
                        raise ValueError(err.decode(errors="replace").strip() or "Не удалось прочитать файл слоёв.")
                    return out
                except subprocess.TimeoutExpired:
                    continue
            proc.kill()
            proc.communicate()
            raise InterruptedError()

    def send(self, **data):
        if not self.cancelled.is_set():
            self.post(dict(layerToken=self.token, **data))

    def load(self):
        try:
            self.layers = json.loads(self.command(self.format + "-info"))
            if not self.layers:
                raise ValueError("Файл не содержит слоёв для просмотра.")
            geometry = None
            try:
                raw = json.loads(self.command("layer-geometry"))
                w, h = raw["width"], raw["height"]
                geometry = {"pixels": [w, h]}
                px, py = raw.get("pixel_x_mm"), raw.get("pixel_y_mm")
                if isinstance(px, (int, float)) and isinstance(py, (int, float)) and px > 0 and py > 0:
                    geometry["bed"] = [w * px, h * py]
            except (OSError, ValueError, KeyError, TypeError):
                pass  # File pixels remain inspectable without trustworthy physical dimensions.
            self.send(layerCount=len(self.layers), layerName=self.path.name,
                      externalLayers=self.external, fileGeometry=geometry)
        except (OSError, ValueError) as exc:
            self.send(layerError=str(exc))

    def show(self, index, difference=False, threshold=None):
        self.validate_index(index)
        if threshold is not None and (type(threshold) is not int or not 0 <= threshold <= 255):
            raise ValueError("Порог должен быть целым числом от 0 до 255.")
        def decode():
            try:
                args = [str(index)]
                if threshold is not None:
                    args += ["--threshold", str(threshold)]
                elif difference:
                    args += ["--difference"]
                header, data = self.command("layer-preview", *args).split(b"\n", 1)
                stats = json.loads(header)
                length = stats.pop("originalBytes")
                original, display = data[:length], data[length:]
                z, exposure = self.layers[index]
                self.send(layerImage=display or original,
                          layerOriginal=original if display else None,
                          layerHistogram=stats["histogram"], layerBounds=stats["bounds"],
                          layerPixels=[stats["width"], stats["height"]],
                          index=index, z=z, exposure=exposure, difference=difference, threshold=threshold)
            except (OSError, ValueError) as exc:
                self.send(layerError=str(exc), index=index, difference=difference, threshold=threshold)
        threading.Thread(target=decode, daemon=True).start()

    def validate_index(self, index):
        if type(index) is not int or not 0 <= index < len(self.layers):
            raise ValueError("Некорректный номер слоя.")
        if self.cancelled.is_set():
            raise ValueError("Просмотр слоёв закрыт.")

    def cancel_cups(self):
        with self.state_lock:
            self.cup_cancelled.set()

    def scan_cups(self, all_checks=False):
        """Analyze on demand in a separate process; keep mask navigation usable."""
        with self.state_lock:
            if self.cancelled.is_set() or not self.cup_lock.acquire(blocking=False):
                return
            self.cup_cancelled.clear()
        self.send(cupAnalysis="running")

        def scan():
            result = None
            status, message = "complete", None
            try:
                result = json.loads(self.command("layer-analysis" if all_checks else "layer-cups", cancel=self.cup_cancelled))
                if not isinstance(result, dict) or not isinstance(result.get("cups"), dict if all_checks else list):
                    raise ValueError("Некорректный отчёт анализа полостей.")
            except InterruptedError:
                status = "cancelled"
            except (OSError, ValueError) as exc:
                status, message = "error", str(exc)
            finally:
                with self.state_lock:
                    # A codec may finish at the same instant as cancellation.
                    if self.cup_cancelled.is_set():
                        status, result, message = "cancelled", None, None
                    payload = dict(cupAnalysis=status)
                    if status == "complete":
                        if all_checks:
                            for layer in result["layers"]:
                                layer.pop("elapsed_s", None)
                            payload["fileAnalysis"] = result
                        else:
                            payload["layerCups"] = result
                    if message:
                        payload["text"] = message
                    self.send(**payload)
                    self.cup_lock.release()

        threading.Thread(target=scan, daemon=True).start()

    def export_png(self, index, destination):
        """Save the original decoded PNG, independent of preview display mode."""
        self.validate_index(index)
        target = Path(destination)
        if target.resolve() == self.path.resolve():
            raise ValueError("Выберите отдельный файл PNG для маски слоя.")
        if not self.export_lock.acquire(blocking=False):
            raise ValueError("Экспорт слоя уже выполняется.")
        def save():
            temporary = None
            try:
                mask = self.command(self.format + "-layer", str(index))
                if not mask.startswith(b"\x89PNG\r\n\x1a\n"):
                    raise ValueError("Декодер не вернул изображение PNG.")
                with tempfile.NamedTemporaryFile(dir=target.parent, prefix="." + target.name + ".",
                                                 suffix=".tmp", delete=False) as output:
                    temporary = Path(output.name)
                    output.write(mask)
                    output.flush()
                    os.fsync(output.fileno())
                with self.state_lock:
                    if self.cancelled.is_set():
                        raise InterruptedError()
                    os.replace(temporary, target)
                temporary = None
                self.send(layerExport="saved", index=index, path=str(target), text="Слой сохранён в PNG.")
            except (OSError, ValueError) as exc:
                self.send(layerExport="error", index=index, text=str(exc))
            finally:
                try:
                    if temporary is not None:
                        temporary.unlink(missing_ok=True)
                finally:
                    self.export_lock.release()
        threading.Thread(target=save, daemon=True).start()

    def validate_stack(self, start, end, mode):
        if mode not in ("zip", "maximum", "heatmap", "gif", "html", "stl"):
            raise ValueError("Неизвестная операция со слоями.")
        if type(start) is not int or type(end) is not int or not 1 <= start <= end <= len(self.layers):
            raise ValueError("Укажите диапазон слоёв от 1 до %d." % len(self.layers))
        self.validate_index(start - 1)

    def cancel_export(self):
        with self.state_lock:
            self.export_cancelled.set()

    @staticmethod
    def validate_stack_options(options):
        if options is None:
            options = {}
        if not isinstance(options, dict):
            raise ValueError("Некорректные параметры экспорта.")
        result = {}
        for key, (default, low, high) in STACK_OPTIONS.items():
            value = options.get(key, default)
            if type(value) is not int or not low <= value <= high:
                raise ValueError("Некорректный параметр экспорта: " + key)
            result[key] = value
        return result

    def export_stack(self, start, end, mode, destination, options=None):
        self.validate_stack(start, end, mode)
        options = self.validate_stack_options(options)
        target = Path(destination)
        if target.resolve() == self.path.resolve():
            raise ValueError("Выберите отдельный файл для экспорта.")
        if not self.export_lock.acquire(blocking=False):
            raise ValueError("Экспорт уже выполняется.")
        self.export_cancelled.clear()
        def save():
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=target.parent, prefix="." + target.name + ".", suffix=".tmp", delete=False) as output:
                    temporary = Path(output.name)
                # One engine process and one codec Reader for the entire range.
                args = []
                for key, value in options.items():
                    args.extend(["--" + key.replace("_", "-"), str(value)])
                self.command("layer-stack", str(start), str(end), mode, str(temporary), "--staging", *args, cancel=self.export_cancelled)
                with self.state_lock:
                    if self.cancelled.is_set():
                        raise InterruptedError()
                    if self.export_cancelled.is_set():
                        raise InterruptedError()
                    os.replace(temporary, target)
                temporary = None
                self.send(stackExport="saved", path=str(target), text="Диапазон сохранён: " + str(target))
            except InterruptedError:
                self.send(stackExport="cancelled", text="Экспорт диапазона отменён.")
            except (OSError, ValueError) as exc:
                self.send(stackExport="error", text=str(exc))
            finally:
                try:
                    if temporary is not None:
                        temporary.unlink(missing_ok=True)
                finally:
                    self.export_lock.release()
        threading.Thread(target=save, daemon=True).start()