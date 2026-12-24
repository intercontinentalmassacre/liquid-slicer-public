"""Edits in original grayscale pixel coordinates, independent of zoom."""
from array import array
from collections import deque
from math import ceil, floor

import numpy as np


TILE = 256
# Keep the packed component tables below roughly 60 MB for noisy input.
MAX_ISLAND_RUNS = 2_000_000


def island_runs(current, previous):
    """Match the slicer: eight-connected >=128, with exact overlap below."""
    if previous is None:
        return ()
    parents, coordinates, supported = array("I"), array("I"), bytearray()
    above = []

    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    for y, row in enumerate(current):
        changes = np.flatnonzero(np.diff(row >= 128, prepend=False, append=False))
        if len(parents) + len(changes)//2 > MAX_ISLAND_RUNS:
            raise ValueError("Маска слишком неоднородна для автоматического удаления островов. Используйте ластик.")
        line = []
        cursor = 0
        for a, b in changes.reshape(-1, 2):
            start, end = int(a), int(b)
            index = len(parents)
            line.append((start, end, index))
            parents.append(index)
            coordinates.extend((y, start, end))
            supported.append(bool((previous[y, start:end] >= 128).any()))
            while cursor < len(above) and above[cursor][1] < start:
                cursor += 1
            for neighbor in range(cursor, len(above)):
                x, _, link = above[neighbor]
                if x > end:
                    break
                a, b = sorted((root(index), root(link)))
                if a != b:
                    parents[b] = a
                    supported[a] |= supported[b]
        above = line
    removed = array("I")
    for i in range(len(parents)):
        if not supported[root(i)]:
            removed.extend(coordinates[3*i:3*i+3])
    return np.frombuffer(removed, dtype="I").reshape(-1, 3)


class MaskEdits:
    def __init__(self, pixels):
        self.pixels = np.array(pixels, dtype=np.uint8, order="C", copy=True)
        self.history = deque()
        self.history_bytes = 0
        self.older_edits = False
        self.stroke = {}

    @property
    def changed(self):
        return self.older_edits or bool(self.history)

    def view(self, ty, tx):
        return self.pixels[ty*TILE:(ty+1)*TILE, tx*TILE:(tx+1)*TILE]

    def remember(self, ty, tx):
        key = ty, tx
        if key not in self.stroke:
            self.stroke[key] = self.view(*key).copy()
        return key

    def finish(self):
        if not self.stroke:
            return
        self.history.append(self.stroke)
        self.history_bytes += sum(tile.nbytes for tile in self.stroke.values())
        self.stroke = {}
        while len(self.history) > 1 and (len(self.history) > 20 or self.history_bytes > 128*1024**2):
            self.history_bytes -= sum(tile.nbytes for tile in self.history.popleft().values())
            self.older_edits = True

    def undo(self):
        if not self.history:
            return ()
        stroke = self.history.pop()
        for key, tile in stroke.items():
            self.view(*key)[:] = tile
            self.history_bytes -= tile.nbytes
        return stroke.keys()

    def paint(self, first, last, radius, value):
        x1, y1 = (floor(p)+.5 for p in first)
        x2, y2 = (floor(p)+.5 for p in last)
        dx, dy = x2-x1, y2-y1
        length2 = dx*dx+dy*dy
        height, width = self.pixels.shape
        left, right = max(0, floor(min(x1,x2)-radius)), min(width, ceil(max(x1,x2)+radius))
        top, bottom = max(0, floor(min(y1,y2)-radius)), min(height, ceil(max(y1,y2)+radius))
        touched = set()
        for ty in range(top//TILE, (bottom-1)//TILE+1):
            t, b = max(top, ty*TILE), min(bottom, (ty+1)*TILE)
            for tx in range(left//TILE, (right-1)//TILE+1):
                l, r = max(left, tx*TILE), min(right, (tx+1)*TILE)
                yy, xx = np.ogrid[t:b, l:r]
                xx, yy = xx+.5-x1, yy+.5-y1
                at = np.clip((xx*dx+yy*dy)/length2, 0, 1) if length2 else 0
                ink = (xx-at*dx)**2+(yy-at*dy)**2 <= radius**2
                region = self.pixels[t:b, l:r]
                if np.any(ink & (region != value)):
                    touched.add(self.remember(ty, tx))
                    region[ink] = value
        return touched

    def erase(self, runs):
        touched = set()
        for y, left, right in runs:
            for tx in range(left//TILE, (right-1)//TILE+1):
                touched.add(self.remember(y//TILE, tx))
            self.pixels[y, left:right] = 0
        self.finish()
        return touched
