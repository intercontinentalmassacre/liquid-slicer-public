"""Native OpenGL surface for the preparation workspace."""
import base64
import ctypes
import json
import logging
import re

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk
import numpy as np

BED_VERTEX = """
in vec2 pos, local;
out vec2 xy;
void main() { xy=local; gl_Position=vec4(pos,0.,1.); }
"""
BED_FRAGMENT = """
in vec2 xy;
out vec4 color;
uniform vec2 bedSize;
uniform vec3 windowColor;
uniform int surface, light, grid;
uniform float shadowOpacity, pixelsPerCssPixel;
uniform vec4 shadowBounds;
uniform sampler2D shadowMap;
float line(float coord, float stepSize, float width) {
    float spacing=stepSize/width;
    float dist=abs(fract(coord/stepSize+.5)-.5)*spacing;
    return (1.-smoothstep(.1,1.,dist))*smoothstep(6.,20.,spacing);
}
float gridLine(float coord, float width) {
    float stepSize=pow(10.,floor(log(6.*width)/log(10.)));
    return max(max(.13*line(coord,stepSize,width),.16*line(coord,5.*stepSize,width)),
               max(.24*line(coord,10.*stepSize,width),.30*line(coord,50.*stepSize,width)));
}
void main() {
    bool bright=light!=0;
    vec3 c;
    if(surface==0){
        float r=clamp(length((xy-vec2(.38,.82))*vec2(.85,1.)),0.,1.);
        vec3 center=bright?windowColor:mix(vec3(.212,.255,.290),windowColor,.35);
        vec3 edge=bright?mix(vec3(.804,.839,.863),windowColor,.28):mix(vec3(.094,.118,.141),windowColor,.35);
        c=mix(center,edge,r);
    } else if(surface==5){
        vec2 distance=max(abs(xy)*1.35-1.,0.)*vec2(11.,7.);
        color=vec4(.098,.145,.184,shadowOpacity*exp(-dot(distance,distance)));
        return;
    } else if(surface==1) {
        vec2 uv=xy/bedSize+.5;
        float t=clamp((uv.x+1.-uv.y)*.5,0.,1.);
        c=bright?mix(vec3(.882,.910,.918),vec3(.714,.761,.780),t)
                :mix(vec3(.275,.333,.369),vec3(.188,.231,.263),t);
        vec2 width=max(fwidth(xy)*pixelsPerCssPixel,vec2(.00001));
        if(grid!=0)c=mix(c,bright?vec3(.325,.396,.443):vec3(.624,.702,.749),
                         max(gridLine(xy.x,width.x),gridLine(xy.y,width.y)));
        vec2 uvShadow=(xy-shadowBounds.xy)/shadowBounds.zw;
        if(shadowOpacity>0. && all(greaterThanEqual(uvShadow,vec2(0.))) && all(lessThanEqual(uvShadow,vec2(1.))))
            c*=1.-texture(shadowMap,uvShadow).r*shadowOpacity;
        vec2 edge=(bedSize*.5-abs(xy))/width;
        c=mix(bright?vec3(.55,.61,.65):vec3(.46,.54,.58),c,smoothstep(0.,1.,min(edge.x,edge.y)));
    } else if(surface==2)c=bright?vec3(.663,.710,.729):vec3(.204,.243,.271);
    else if(surface==3)c=bright?vec3(.541,.600,.631):vec3(.196,.243,.278);
    else c=bright?vec3(.447,.506,.541):vec3(.149,.196,.227);
    color=vec4(c,1.);
}
"""


class PrepareScene(Gtk.GLArea):
    def __init__(self, view):
        super().__init__(hexpand=True, vexpand=True, can_target=False, auto_render=False,
                         has_depth_buffer=True)
        self.view = view
        self.set_required_version(3, 0)
        self.sources = self.frame = self.program = self.plain_program = None
        self.vao = self.bed_program = self.bed_vbo = self.shadow_texture = 0
        self.gpu_buffers = {}
        self.viewport = (1, 1)
        self.buffers = {}
        self.pending = []
        self.dirty = {}
        self.failed = False
        manager = view.get_user_content_manager()
        manager.register_script_message_handler("liquidScene", None)
        manager.connect("script-message-received::liquidScene", self.receive)
        self.connect("resize", self.resize_viewport)
        self.connect("render", self.render_scene)
        self.connect("unrealize", self.release)
        self.connect("realize", self.check_context)

    def resize_viewport(self, _, width, height):
        self.viewport = (width, height)

    def check_context(self, *_):
        if self.get_error():
            self.fallback(self.get_error())

    def fallback(self, error):
        if not self.failed:
            logging.warning("GTK preparation renderer: %s", error)
        self.failed = True
        self.buffers.clear()
        self.pending.clear()
        self.frame = None
        self.release()
        self.view.evaluate_javascript(
            "window.liquidSceneFailed=true;window.liquidSceneFallback?.()", -1, None, None, None, None, None)

    def receive(self, manager, value):
        message = json.loads(value.to_string())
        if "shaders" in message and self.failed:
            self.fallback(self.get_error() or "GL unavailable")
        if self.failed:
            return
        if "shaders" in message:
            self.sources = message["shaders"]
            self.pending.clear()
            self.frame = None
        elif "buffer" in message:
            if "bytes" in message:
                message["bytes"] = base64.b64decode(message["bytes"])
            self.pending.append(message)
        elif "frame" in message:
            for change in self.pending:
                key = change["buffer"]
                if "size" in change:
                    self.buffers[key] = bytearray(change["size"])
                    self.dirty[key] = None
                else:
                    start, data = change["offset"], change["bytes"]
                    self.buffers[key][start:start+len(data)] = data
                    patches = self.dirty.setdefault(key, [])
                    if patches is not None:
                        patches.append((start, len(data)))
            self.pending.clear()
            self.frame = message["frame"]
            if self.frame["empty"] and self.buffers:
                # Release the last mesh when the user clears or switches plates.
                self.dirty = dict.fromkeys(self.buffers)
                self.buffers.clear()
            self.queue_render()

    def initialize(self, context):
        from OpenGL import GL
        from OpenGL.GL.shaders import compileProgram, compileShader
        from OpenGL.raw.GL.VERSION.GL_2_0 import glVertexAttribPointer
        self.gl = GL
        self.pointer = glVertexAttribPointer
        es = context.get_use_es()
        header = "#version 300 es\nprecision highp float;\n" if es else "#version 150\n"

        def program(vertex, fragment, defines=""):
            def source(body):
                body = re.sub(r"^#version[^\n]+\n", "", body)
                if not es:
                    body = re.sub(r"precision highp float;|\b(highp|mediump|lowp)\b", "", body)
                return header + defines + body
            return compileProgram(compileShader(source(vertex), GL.GL_VERTEX_SHADER),
                                  compileShader(source(fragment), GL.GL_FRAGMENT_SHADER), validate=False)

        self.vao = GL.glGenVertexArrays(1)
        GL.glBindVertexArray(self.vao)
        self.program = program(*self.sources)
        # llvmpipe can skip the model-position varying and fragment discard
        # for ordinary triangles. Keep the general shader for overlays/sections.
        if b"llvmpipe" in (GL.glGetString(GL.GL_RENDERER) or b"").lower():
            self.plain_program = program(*self.sources, defines="#define PLAIN_SURFACE\n")
        self.bed_program = program(BED_VERTEX, BED_FRAGMENT)
        self.bed_vbo = GL.glGenBuffers(1)
        self.shadow_texture = GL.glGenTextures(1)
        self.shadow_ready = False
        self.gpu_buffers = {}
        self.locations = {}
        self.dirty = dict.fromkeys(self.buffers)
        if not es:
            GL.glEnable(GL.GL_PROGRAM_POINT_SIZE)

    def release(self, *_):
        if not self.vao:
            return
        self.make_current()
        if not self.get_error():
            gl = self.gl
            buffers = [self.bed_vbo, *self.gpu_buffers.values()]
            gl.glDeleteBuffers(len(buffers), buffers)
            gl.glDeleteTextures([self.shadow_texture])
            gl.glDeleteVertexArrays(1, [self.vao])
            gl.glDeleteProgram(self.bed_program)
            for program in (self.program, self.plain_program):
                if program:
                    gl.glDeleteProgram(program)
        self.vao = self.bed_program = self.bed_vbo = self.shadow_texture = 0
        self.gpu_buffers.clear()
        self.program = self.plain_program = None

    def location(self, program, name, attribute=False):
        key = program, name, attribute
        if key not in self.locations:
            query = self.gl.glGetAttribLocation if attribute else self.gl.glGetUniformLocation
            self.locations[key] = query(program, name)
        return self.locations[key]

    def bind_buffer(self, key, target):
        if key not in self.gpu_buffers:
            self.gpu_buffers[key] = self.gl.glGenBuffers(1)
        self.gl.glBindBuffer(target, self.gpu_buffers[key])

    def upload(self):
        gl = self.gl
        for key, patches in self.dirty.items():
            if key == 0:
                continue
            self.bind_buffer(key, gl.GL_ARRAY_BUFFER)
            data = np.frombuffer(self.buffers.get(key, b""), dtype=np.uint8)
            if patches is None:
                gl.glBufferData(gl.GL_ARRAY_BUFFER, data.nbytes, data, gl.GL_DYNAMIC_DRAW)
            else:
                for start, size in patches:
                    gl.glBufferSubData(gl.GL_ARRAY_BUFFER, start, size, data[start:start+size])

    def draw_bed(self, bed, draw_background=True):
        gl = self.gl
        program = self.bed_program
        gl.glUseProgram(program)
        loc = lambda name: self.location(program, name)
        found, bg = self.get_style_context().lookup_color("window_bg_color")
        background = (bg.red, bg.green, bg.blue) if found else ((.96,.96,.96) if bed["light"] else (.16,.16,.15))
        gl.glUniform3f(loc("windowColor"), *background)
        gl.glUniform1f(loc("pixelsPerCssPixel"), self.viewport[0]/max(1, self.frame["cssWidth"]))
        gl.glUniform1i(loc("light"), bed["light"])
        gl.glUniform1i(loc("grid"), bed["grid"] and bed["eye"][2] > .015)
        gl.glUniform2f(loc("bedSize"), *bed["size"][:2])
        gl.glActiveTexture(gl.GL_TEXTURE0)
        gl.glBindTexture(gl.GL_TEXTURE_2D, self.shadow_texture)
        footprint = bed["footprint"]
        if footprint and (0 in self.dirty or not self.shadow_ready):
            gl.glPixelStorei(gl.GL_UNPACK_ALIGNMENT, 1)
            gl.glTexImage2D(gl.GL_TEXTURE_2D, 0, gl.GL_R8, *footprint["size"], 0, gl.GL_RED,
                            gl.GL_UNSIGNED_BYTE, np.frombuffer(self.buffers[0], dtype=np.uint8))
            gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MIN_FILTER, gl.GL_LINEAR)
            gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MAG_FILTER, gl.GL_LINEAR)
            self.shadow_ready = True
        elif draw_background and 0 in self.dirty:
            self.shadow_ready = False
        gl.glUniform4f(loc("shadowBounds"), *(footprint["bounds"] if footprint else (0, 0, 1, 1)))
        gl.glBindBuffer(gl.GL_ARRAY_BUFFER, self.bed_vbo)
        for i, name in enumerate(("pos", "local")):
            attr = self.location(program, name, True)
            gl.glEnableVertexAttribArray(attr)
            self.pointer(attr, 2, gl.GL_FLOAT, False, 16, ctypes.c_void_p(i*8))

        def quad(surface, corners, local):
            vertices = np.array([(*p, *uv) for p, uv in zip(corners, local)], dtype=np.float32)
            gl.glBufferData(gl.GL_ARRAY_BUFFER, vertices.nbytes, vertices, gl.GL_STREAM_DRAW)
            gl.glUniform1i(loc("surface"), surface)
            gl.glDrawArrays(gl.GL_TRIANGLE_FAN, 0, 4)

        square = [(-1,-1), (1,-1), (1,1), (-1,1)]
        if draw_background:
            quad(0, square, [(0,0), (1,0), (1,1), (0,1)])
        if bed["underlay"]:
            gl.glEnable(gl.GL_BLEND)
            gl.glBlendFuncSeparate(gl.GL_SRC_ALPHA, gl.GL_ONE_MINUS_SRC_ALPHA, gl.GL_ONE, gl.GL_ONE_MINUS_SRC_ALPHA)
            gl.glUniform1f(loc("shadowOpacity"), (.29 if bed["light"] else .65)*min(1., bed["eye"][2]*5))
            quad(5, bed["underlay"], square)
            gl.glDisable(gl.GL_BLEND)
        gl.glUniform1f(loc("shadowOpacity"), footprint["opacity"] * (.33 if bed["light"] else .46) if footprint else 0.)
        top, base = bed["top"], bed["base"]
        for i, normal in enumerate(((0,-1), (1,0), (0,1), (-1,0))):
            if sum(a*b for a, b in zip(normal, bed["eye"])) > 0:
                j = (i+1) % 4
                quad(3 if normal[0] else 4, [top[i], top[j], base[j], base[i]], square)
        above = bed["eye"][2] >= 0
        quad(1 if above else 2, top if above else base,
             [(x*bed["size"][0]/2, y*bed["size"][1]/2) for x, y in square])
        for name in ("pos", "local"):
            gl.glDisableVertexAttribArray(self.location(program, name, True))

    def draw_mesh(self, draws):
        gl = self.gl
        gl.glEnable(gl.GL_DEPTH_TEST)
        gl.glBlendFunc(gl.GL_ONE, gl.GL_ONE_MINUS_SRC_ALPHA)
        for draw in draws:
            if "markers" in draw:
                self.bind_buffer(draw["markers"], gl.GL_ARRAY_BUFFER)
                coords = np.asarray(draw["values"], dtype=np.float32)
                gl.glBufferData(gl.GL_ARRAY_BUFFER, coords.nbytes, coords, gl.GL_STREAM_DRAW)
                continue
            uniforms = draw["uniforms"]
            program = self.program
            if (self.plain_program and draw["mode"] == gl.GL_TRIANGLES and not uniforms["markers"]
                    and not uniforms["showOverhangs"] and uniforms["sectionTop"] == 3.4e38):
                program = self.plain_program
            gl.glUseProgram(program)
            for name, value in uniforms.items():
                slot = self.location(program, name)
                if name in ("projection", "lightFrame"):
                    gl.glUniformMatrix3fv(slot, 1, False, value)
                elif isinstance(value, list):
                    gl.glUniform3f(slot, *value)
                elif name in ("markers", "supports", "dimmed", "showOverhangs"):
                    gl.glUniform1i(slot, value)
                else:
                    gl.glUniform1f(slot, value)
            for name in ("pos", "normal", "cavity"):
                slot = self.location(program, name, True)
                attr = draw["attributes"].get(name, [0,0,0])
                if isinstance(attr, list):
                    gl.glDisableVertexAttribArray(slot)
                    gl.glVertexAttrib3f(slot, *attr)
                else:
                    self.bind_buffer(attr["id"], gl.GL_ARRAY_BUFFER)
                    gl.glEnableVertexAttribArray(slot)
                    self.pointer(slot, 3, attr["type"], attr["normalized"], 0, None)
            gl.glDepthFunc(draw["depth"])
            gl.glColorMask(*([draw["writeColor"]] * 4))
            (gl.glEnable if draw["blend"] else gl.glDisable)(gl.GL_BLEND)
            if draw["indexed"]:
                self.bind_buffer(draw["indices"], gl.GL_ELEMENT_ARRAY_BUFFER)
                gl.glDrawElements(draw["mode"], draw["count"], gl.GL_UNSIGNED_INT, ctypes.c_void_p(draw["first"]*4))
            else:
                gl.glDrawArrays(draw["mode"], draw["first"], draw["count"])

    def render_scene(self, _, context):
        if self.failed or not self.frame or not self.sources:
            return True
        try:
            if self.program is None:
                self.initialize(context)
            gl = self.gl
            gl.glBindVertexArray(self.vao)
            self.upload()
            w, h = self.viewport
            x, y, width, height = self.frame["rect"]
            gl.glViewport(round(x*w), round((1-y-height)*h), round(width*w), round(height*h))
            gl.glDisable(gl.GL_SCISSOR_TEST)
            gl.glDisable(gl.GL_CULL_FACE)
            gl.glDisable(gl.GL_BLEND)
            gl.glDisable(gl.GL_DEPTH_TEST)
            gl.glDepthMask(True)
            gl.glColorMask(True, True, True, True)
            gl.glClearColor(0., 0., 0., 0.)
            gl.glClear(gl.GL_COLOR_BUFFER_BIT | gl.GL_DEPTH_BUFFER_BIT)
            bed = self.frame["bed"]
            self.draw_bed(bed)
            for other in bed.get("neighbors", ()):
                self.draw_bed(dict(bed, **other, footprint=None, underlay=None), draw_background=False)
            self.dirty.clear()
            self.draw_mesh(self.frame["draws"])
            gl.glColorMask(True, True, True, True)
            gl.glBindVertexArray(0)
        except Exception as error:
            self.fallback(error)
        return True
