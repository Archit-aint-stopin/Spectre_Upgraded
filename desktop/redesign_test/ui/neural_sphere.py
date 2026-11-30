"""
Holographic neural sphere, rendered natively with QPainter.

No browser, no OpenGL, no external assets. Node positions are projected with
NumPy; edges and nodes are drawn in a few depth-sorted batches so a frame
costs only a handful of paint calls.

The widget is driven entirely by two inputs supplied by the application:

  * set_state(...)               -> IDLE / LISTENING / THINKING / SPEAKING
  * set_level_provider(callable) -> returns a 0..1 audio level each frame
                                    (microphone RMS while listening, the
                                    synthesized Piper audio RMS while
                                    speaking)

Nothing here is driven by decorative random "fake audio".
"""

import math
import time

import numpy as np

from PySide6.QtCore import Qt, QLineF, QPointF, QRectF, QSize, QTimer
from PySide6.QtGui import (
    QBrush, QColor, QPainter, QPainterPath, QPen, QRadialGradient,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from ui.theme import CYAN, VIOLET, WHITE_CYAN, make_font, rgba


class CoreState:
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    ALL = (IDLE, LISTENING, THINKING, SPEAKING)


# Target look for each state. The live values glide toward these.
_PROFILES = {
    CoreState.IDLE: dict(
        rot=0.16, glow=0.40, jitter=0.010, pulses=3.0, pulse_speed=0.45,
        ring=0.30, edge=0.55, dust=0.55, ripple=0.0, breath=0.020,
    ),
    CoreState.LISTENING: dict(
        rot=0.30, glow=0.75, jitter=0.020, pulses=9.0, pulse_speed=0.85,
        ring=0.85, edge=0.78, dust=1.00, ripple=0.9, breath=0.010,
    ),
    CoreState.THINKING: dict(
        rot=0.70, glow=0.85, jitter=0.032, pulses=22.0, pulse_speed=1.60,
        ring=0.45, edge=0.88, dust=1.40, ripple=0.0, breath=0.008,
    ),
    CoreState.SPEAKING: dict(
        rot=0.32, glow=0.80, jitter=0.010, pulses=11.0, pulse_speed=1.10,
        ring=1.00, edge=0.82, dust=1.00, ripple=0.9, breath=0.006,
    ),
}

_FOCAL = 3.6          # perspective focal length
_DEPTH_BINS = 4
_MAX_PULSES = 26
_HIST_LEN = 48        # audio history samples (mirrored into a 96-pt ring)


def _c(r, g, b, a):
    return QColor(int(r), int(g), int(b), int(max(0, min(255, a))))


def _rot_x(angle):
    c, s = math.cos(angle), math.sin(angle)
    return np.array(
        [[1, 0, 0], [0, c, -s], [0, s, c]], dtype=np.float32
    )


def _rot_y(angle):
    c, s = math.cos(angle), math.sin(angle)
    return np.array(
        [[c, 0, s], [0, 1, 0], [-s, 0, c]], dtype=np.float32
    )


class NeuralSphere(QWidget):
    """Animated 3D-looking neural sphere."""

    def __init__(self, parent=None, compact=False, fps=30, idle_fps=24):
        super().__init__(parent)
        self.compact = compact
        self.post_paint = None  # optional callable(painter, cx, cy, R, boost)

        self._state = CoreState.IDLE
        self._cur = dict(_PROFILES[CoreState.IDLE])
        self._level_provider = None
        self._level = 0.0
        self._boost = 0.0
        self._boost_target = 0.0
        self._angle = 0.0
        self._time = 0.0
        self._ring_angle = 0.0
        self._ripple_dir = 1.0
        self._rng = np.random.default_rng(99)
        self._frame_ms_active = int(1000 / max(1, fps))
        self._frame_ms_idle = int(1000 / max(1, idle_fps))
        self._last_tick = time.perf_counter()

        self._build_structure()

        self._hist = np.zeros(_HIST_LEN, dtype=np.float32)
        self._pulses = []
        for _ in range(_MAX_PULSES):
            self._pulses.append(self._new_pulse(initial=True))

        self.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        if compact:
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        else:
            self.setMinimumSize(220, 220)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def set_state(self, state):
        if state not in CoreState.ALL or state == self._state:
            return
        self._state = state
        if state == CoreState.LISTENING:
            self._ripple_dir = 1.0     # rings travel inward (incoming audio)
        elif state == CoreState.SPEAKING:
            self._ripple_dir = -1.0    # rings travel outward (outgoing audio)
        self._apply_interval()

    def state(self):
        return self._state

    def set_level_provider(self, provider):
        """provider() -> float 0..1, sampled once per frame."""
        self._level_provider = provider

    def set_boost(self, value):
        """0..1 extra energy (used for orb hover)."""
        self._boost_target = max(0.0, min(1.0, float(value)))

    # ------------------------------------------------------------------
    # Lifecycle: only animate while visible
    # ------------------------------------------------------------------

    def showEvent(self, event):
        self._last_tick = time.perf_counter()
        self._apply_interval()
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _apply_interval(self):
        interval = (
            self._frame_ms_idle
            if self._state == CoreState.IDLE
            else self._frame_ms_active
        )
        self._timer.setInterval(interval)

    # ------------------------------------------------------------------
    # Geometry of the neural structure (built once)
    # ------------------------------------------------------------------

    def _build_structure(self):
        rng = np.random.default_rng(5 if self.compact else 11)
        n_out = 46 if self.compact else 118
        n_in = 16 if self.compact else 42
        k_out = 2 if self.compact else 3

        idx = np.arange(n_out) + 0.5
        phi = np.arccos(1.0 - 2.0 * idx / n_out)
        theta = math.pi * (1.0 + 5.0 ** 0.5) * idx
        outer = np.stack(
            [np.cos(theta) * np.sin(phi), np.cos(phi), np.sin(theta) * np.sin(phi)],
            axis=1,
        )
        outer += rng.normal(0.0, 0.045, outer.shape)
        outer /= np.linalg.norm(outer, axis=1, keepdims=True)

        inner = rng.normal(size=(n_in, 3))
        inner /= np.linalg.norm(inner, axis=1, keepdims=True)
        inner *= rng.uniform(0.38, 0.68, (n_in, 1))

        pts = np.vstack([outer, inner]).astype(np.float32)
        total = n_out + n_in
        radii = np.linalg.norm(pts, axis=1)

        dist = np.linalg.norm(pts[:, None, :] - pts[None, :, :], axis=2)
        np.fill_diagonal(dist, np.inf)

        edges = {}

        def add_edge(a, b, cls):
            a, b = int(a), int(b)
            if a == b:
                return
            if radii[a] < radii[b]:      # orient outer -> inner
                a, b = b, a
            edges.setdefault((min(a, b), max(a, b)), (a, b, cls))

        for i in range(n_out):
            for j in np.argsort(dist[i, :n_out])[:k_out]:
                add_edge(i, j, 0)

        for i in range(n_out, total):
            for j in np.argsort(dist[i, n_out:])[:2]:
                add_edge(i, n_out + j, 1)
            for j in np.argsort(dist[i, :n_out])[: 1 if self.compact else 2]:
                add_edge(i, j, 1)

        chords = 3 if self.compact else 10
        attempts = 0
        while chords > 0 and attempts < 400:
            attempts += 1
            a, b = rng.integers(0, n_out, 2)
            if 0.9 < dist[a, b] < 1.5:
                add_edge(a, b, 1)
                chords -= 1

        edge_list = list(edges.values())
        self._pts = pts
        self._layer = np.array([0] * n_out + [1] * n_in, dtype=np.int8)
        self._phase = rng.uniform(0.0, 2 * math.pi, total).astype(np.float32)
        self._wobble = rng.uniform(0.8, 1.8, total).astype(np.float32)
        self._edge_i = np.array([e[0] for e in edge_list], dtype=np.int32)
        self._edge_j = np.array([e[1] for e in edge_list], dtype=np.int32)
        self._edge_cls = np.array([e[2] for e in edge_list], dtype=np.int8)
        self._edge_count = len(edge_list)

        # Floating dust (full size only).
        if not self.compact:
            m = 38
            self._dust_r = rng.uniform(1.15, 1.75, m).astype(np.float32)
            self._dust_theta = rng.uniform(0, 2 * math.pi, m).astype(np.float32)
            self._dust_phi = np.arccos(rng.uniform(-1, 1, m)).astype(np.float32)
            self._dust_w = (
                rng.uniform(0.05, 0.25, m) * rng.choice([-1, 1], m)
            ).astype(np.float32)
            self._dust_tw = rng.uniform(0, 2 * math.pi, m).astype(np.float32)

            a = np.linspace(0, 2 * math.pi, 73, dtype=np.float32)
            self._ring_unit = np.stack(
                [np.cos(a), np.zeros_like(a), np.sin(a)], axis=1
            )
            # (radius, tilt about X, tilt about Z, spin speed)
            self._rings = [
                (1.34, 1.22, 0.15, 0.35),
                (1.52, -0.62, -0.25, -0.22),
            ]

    def _new_pulse(self, initial=False):
        return [
            int(self._rng.integers(0, max(1, self._edge_count))),    # edge
            float(self._rng.random() if initial else 0.0),           # progress
            float(self._rng.uniform(0.7, 1.3)),                      # speed
            1 if self._rng.random() < 0.5 else -1,                   # direction
        ]

    # ------------------------------------------------------------------
    # Animation step
    # ------------------------------------------------------------------

    def _tick(self):
        now = time.perf_counter()
        dt = min(0.1, max(0.001, now - self._last_tick))
        self._last_tick = now
        self._advance(dt)
        self.update()

    def _advance(self, dt):
        self._time += dt

        # Glide live parameters toward the state's profile.
        k = 1.0 - math.exp(-dt * 3.5)
        target = _PROFILES[self._state]
        for key, value in target.items():
            self._cur[key] += (value - self._cur[key]) * k

        self._boost += (self._boost_target - self._boost) * (
            1.0 - math.exp(-dt * 8.0)
        )

        # Real audio level: fast attack, slower release.
        raw = 0.0
        if self._level_provider is not None:
            try:
                raw = float(self._level_provider())
            except Exception:
                raw = 0.0
        raw = max(0.0, min(1.0, raw))
        rate = 30.0 if raw > self._level else 7.0
        self._level += (raw - self._level) * (1.0 - math.exp(-dt * rate))

        # Circular audio history (oldest -> newest).
        self._hist[:-1] = self._hist[1:]
        self._hist[-1] = self._level

        speed = self._cur["rot"] * (1.0 + 1.2 * self._boost)
        self._angle += speed * dt
        self._ring_angle += dt

        # Signal pulses travelling along neural pathways.
        pulse_speed = self._cur["pulse_speed"] * (1.0 + self._boost)
        for pulse in self._pulses:
            pulse[1] += dt * pulse_speed * pulse[2]
            if pulse[1] >= 1.0:
                fresh = self._new_pulse()
                if self._state == CoreState.LISTENING:
                    fresh[3] = 1      # outer -> inner: incoming
                elif self._state == CoreState.SPEAKING:
                    fresh[3] = -1     # inner -> outer: outgoing
                pulse[0], pulse[1], pulse[2], pulse[3] = fresh

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------

    def paintEvent(self, event):
        w, h = self.width(), self.height()
        if w < 8 or h < 8:
            return

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        cur = self._cur
        lvl = self._level
        boost = self._boost
        t = self._time

        cx, cy = w / 2.0, h / 2.0
        R = min(w, h) * 0.5 * (0.64 if self.compact else 0.58)
        s = max(0.6, R / 260.0)

        glow = min(1.3, cur["glow"] + 0.35 * boost + 0.45 * lvl)

        # --- halo ----------------------------------------------------
        halo_r = R * (1.55 if self.compact else 1.62)
        halo = QRadialGradient(QPointF(cx, cy), halo_r)
        halo.setColorAt(0.0, _c(*CYAN, 62 * glow))
        halo.setColorAt(0.38, _c(70, 70, 230, 34 * glow))
        halo.setColorAt(0.70, _c(*VIOLET, 14 * glow))
        halo.setColorAt(1.0, _c(0, 0, 0, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(halo))
        p.drawEllipse(QPointF(cx, cy), halo_r, halo_r)

        # --- rotation + displaced node positions ---------------------
        breath = math.sin(t * 0.9) * cur["breath"]
        pulse_scale = 1.0 + breath + 0.05 * lvl + 0.02 * boost
        wobble = cur["jitter"] * np.sin(t * self._wobble * 1.4 + self._phase)
        if lvl > 0.02:
            wobble = wobble + 0.075 * lvl * (
                0.5 + 0.5 * np.sin(self._phase * 3.0 + t * 9.0)
            )
        disp = (self._pts * (1.0 + wobble)[:, None]) * pulse_scale

        tilt = 0.38 + 0.08 * math.sin(t * 0.21)
        rot = _rot_x(tilt) @ _rot_y(self._angle)
        q = disp @ rot.T

        persp = _FOCAL / (_FOCAL - q[:, 2])
        sx = cx + q[:, 0] * persp * R
        sy = cy - q[:, 1] * persp * R
        depth = np.clip((q[:, 2] / 1.1 + 1.0) * 0.5, 0.0, 1.0)

        # --- dust + orbit rings (full size only) ---------------------
        if not self.compact:
            self._paint_dust(p, cx, cy, R, s, t, lvl, cur, rot)
            self._paint_rings(p, cx, cy, R, s, cur)
            self._paint_ripples(p, cx, cy, R, t, cur, lvl)

        # --- edges: depth-binned batches -----------------------------
        edge_alpha = cur["edge"] * (0.82 if self.compact else 1.0) * (
            0.8 + 0.4 * min(1.0, glow)
        ) * (1.0 + 0.5 * boost)
        ei, ej = self._edge_i, self._edge_j
        x1 = sx[ei].tolist()
        y1 = sy[ei].tolist()
        x2 = sx[ej].tolist()
        y2 = sy[ej].tolist()
        edge_depth = (depth[ei] + depth[ej]) * 0.5
        edge_bin = np.minimum(
            (edge_depth * _DEPTH_BINS).astype(np.int32), _DEPTH_BINS - 1
        ).tolist()
        cls_list = self._edge_cls.tolist()

        buckets = {}
        for n in range(self._edge_count):
            buckets.setdefault((cls_list[n], edge_bin[n]), []).append(
                QLineF(x1[n], y1[n], x2[n], y2[n])
            )

        base_width = max(0.6, s * 0.85)
        for (cls, b), lines in buckets.items():
            frac = (b + 0.5) / _DEPTH_BINS
            color = CYAN if cls == 0 else VIOLET
            alpha = 150 * (0.22 + 0.78 * frac) * edge_alpha
            if b >= _DEPTH_BINS - 2 and not self.compact:
                p.setPen(QPen(_c(*color, alpha * 0.30), base_width * 3.2))
                p.drawLines(lines)
            p.setPen(QPen(_c(*color, alpha), base_width * (0.7 + 0.6 * frac)))
            p.drawLines(lines)

        # --- nodes ---------------------------------------------------
        xs = sx.tolist()
        ys = sy.tolist()
        node_bin = np.minimum(
            (depth * _DEPTH_BINS).astype(np.int32), _DEPTH_BINS - 1
        ).tolist()
        node_depth = depth.tolist()
        layer = self._layer.tolist()
        node_scale = (1.0 + 0.5 * boost) * (1.0 + 0.35 * lvl)

        p.setPen(Qt.PenStyle.NoPen)
        groups = {}
        for n in range(len(xs)):
            groups.setdefault((layer[n], node_bin[n]), []).append(n)

        for (lay, b), members in groups.items():
            frac = (b + 0.5) / _DEPTH_BINS
            color = CYAN if lay == 0 else (167, 139, 250)
            if frac > 0.6:
                mix = (frac - 0.6) / 0.4
                color = tuple(
                    color[k] + (WHITE_CYAN[k] - color[k]) * 0.55 * mix
                    for k in range(3)
                )
            core_alpha = 255 * (0.35 + 0.65 * frac) * min(1.0, 0.6 + glow * 0.5)
            p.setBrush(_c(*color, core_alpha))
            halo_brush = _c(*color, 38 * glow * frac)
            for n in members:
                r = max(0.7, s * (1.0 + 2.0 * node_depth[n]) * node_scale)
                if b == _DEPTH_BINS - 1 and not self.compact:
                    p.setBrush(halo_brush)
                    p.drawEllipse(QPointF(xs[n], ys[n]), r * 2.6, r * 2.6)
                    p.setBrush(_c(*color, core_alpha))
                p.drawEllipse(QPointF(xs[n], ys[n]), r, r)

        # --- travelling pulses ---------------------------------------
        active = int(round(cur["pulses"] * (1.0 + boost * 0.6)))
        active = max(0, min(_MAX_PULSES, active))
        for idx in range(active):
            e, prog, _spd, direction = self._pulses[idx]
            a = int(ei[e])
            b = int(ej[e])
            if direction < 0:
                a, b = b, a
            px = sx[a] + (sx[b] - sx[a]) * prog
            py = sy[a] + (sy[b] - sy[a]) * prog
            fade = math.sin(math.pi * prog)
            violet = self._state == CoreState.THINKING and idx % 2 == 1
            color = (190, 160, 255) if violet else WHITE_CYAN
            glow_color = VIOLET if violet else CYAN
            p.setBrush(_c(*glow_color, 70 * fade))
            p.drawEllipse(QPointF(px, py), s * 5.0, s * 5.0)
            p.setBrush(_c(*color, 235 * fade))
            p.drawEllipse(QPointF(px, py), max(0.8, s * 1.9), max(0.8, s * 1.9))

        # --- audio ring (circular waveform of real recent levels) ----
        if not self.compact:
            self._paint_audio_ring(p, cx, cy, R, t, cur, lvl)

        if self.post_paint is not None:
            self.post_paint(p, cx, cy, R, boost)

        p.end()

    # ---- helpers ----------------------------------------------------

    def _paint_dust(self, p, cx, cy, R, s, t, lvl, cur, rot):
        theta = self._dust_theta + self._dust_w * t * (0.6 + cur["dust"])
        x = self._dust_r * np.sin(self._dust_phi) * np.cos(theta)
        y = self._dust_r * np.cos(self._dust_phi)
        z = self._dust_r * np.sin(self._dust_phi) * np.sin(theta)
        q = np.stack([x, y, z], axis=1) @ rot.T
        persp = _FOCAL / (_FOCAL - q[:, 2])
        px = (cx + q[:, 0] * persp * R).tolist()
        py = (cy - q[:, 1] * persp * R).tolist()
        tw = (0.5 + 0.5 * np.sin(t * 1.5 + self._dust_tw))
        alpha = (35 + 130 * tw * min(1.0, 0.4 + cur["dust"] * 0.5)).tolist()
        size = max(0.7, s * (0.9 + 0.8 * lvl))
        p.setPen(Qt.PenStyle.NoPen)
        for n in range(len(px)):
            p.setBrush(_c(*WHITE_CYAN, alpha[n]))
            p.drawEllipse(QPointF(px[n], py[n]), size, size)

    def _paint_rings(self, p, cx, cy, R, s, cur):
        view = _rot_x(0.20)
        for index, (radius, tilt_x, tilt_z, spin) in enumerate(self._rings):
            ring_rot = (
                view
                @ _rot_x(tilt_x)
                @ _rot_y(self._ring_angle * spin)
            )
            q = (self._ring_unit * radius) @ ring_rot.T
            persp = _FOCAL / (_FOCAL - q[:, 2])
            px = (cx + q[:, 0] * persp * R).tolist()
            py = (cy - q[:, 1] * persp * R).tolist()
            front = (q[:, 2] >= 0).tolist()
            back_lines, front_lines = [], []
            for n in range(len(px) - 1):
                line = QLineF(px[n], py[n], px[n + 1], py[n + 1])
                (front_lines if front[n] else back_lines).append(line)
            strength = cur["ring"] * (1.0 if index == 0 else 0.6)
            p.setPen(QPen(_c(*CYAN, 34 * strength), max(0.6, s * 0.7)))
            p.drawLines(back_lines)
            p.setPen(QPen(_c(*CYAN, 100 * strength), max(0.7, s * 0.9)))
            p.drawLines(front_lines)

            if index == 0:
                # Orbiting satellite particle.
                a = self._ring_angle * 0.9
                sat = np.array(
                    [[math.cos(a), 0.0, math.sin(a)]], dtype=np.float32
                ) * radius
                qs = sat @ ring_rot.T
                ps = _FOCAL / (_FOCAL - qs[0, 2])
                sx_ = cx + qs[0, 0] * ps * R
                sy_ = cy - qs[0, 1] * ps * R
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(_c(*CYAN, 60 + 80 * strength))
                p.drawEllipse(QPointF(sx_, sy_), s * 6.0, s * 6.0)
                p.setBrush(_c(*WHITE_CYAN, 240))
                p.drawEllipse(QPointF(sx_, sy_), s * 2.2, s * 2.2)

    def _paint_ripples(self, p, cx, cy, R, t, cur, lvl):
        amount = cur["ripple"]
        if amount < 0.03:
            return
        p.setBrush(Qt.BrushStyle.NoBrush)
        for k in range(3):
            phase = (t * 0.7 + k / 3.0) % 1.0
            if self._ripple_dir > 0:       # listening: contract toward core
                radius = R * (1.62 - 0.55 * phase)
            else:                          # speaking: expand away from core
                radius = R * (1.08 + 0.55 * phase)
            fade = math.sin(math.pi * phase)
            alpha = (22 + 110 * self._level) * fade * amount
            p.setPen(QPen(_c(*CYAN, alpha), 1.1))
            p.drawEllipse(QPointF(cx, cy), radius, radius)

    def _paint_audio_ring(self, p, cx, cy, R, t, cur, lvl):
        half = self._hist[: _HIST_LEN]
        values = np.concatenate([half, half[::-1]])      # seamless, mirrored
        count = len(values)
        base = R * 1.20
        amp = R * 0.16
        path = QPainterPath()
        for k in range(count):
            angle = (k / count) * 2.0 * math.pi - math.pi / 2.0
            mod = 0.65 + 0.35 * math.sin(k * 0.9 + t * 3.0)
            radius = base + amp * float(values[k]) * mod
            point = QPointF(
                cx + math.cos(angle) * radius,
                cy + math.sin(angle) * radius,
            )
            if k == 0:
                path.moveTo(point)
            else:
                path.lineTo(point)
        path.closeSubpath()
        alpha = 30 + 110 * cur["ring"] * (0.35 + lvl)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_c(*CYAN, alpha * 0.35), 3.2))
        p.drawPath(path)
        p.setPen(QPen(_c(*WHITE_CYAN, alpha), 1.1))
        p.drawPath(path)


# ----------------------------------------------------------------------
# State badge: icon-shape + text so state is never colour-only
# ----------------------------------------------------------------------

class StateBadge(QWidget):
    """Small status chip: a state-specific shape plus a text label."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = CoreState.IDLE
        self._text = "IDLE"
        self._phase = 0.0
        self.setFixedHeight(30)
        self.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        self._timer = QTimer(self)
        self._timer.setInterval(70)
        self._timer.timeout.connect(self._step)

    def set_state(self, state, text=None):
        self._state = state
        self._text = text or state.upper()
        self.updateGeometry()
        if state == CoreState.IDLE or not self.isVisible():
            self._timer.stop()
        else:
            self._timer.start()
        self.update()

    def showEvent(self, event):
        if self._state != CoreState.IDLE:
            self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def sizeHint(self):
        metrics = self.fontMetrics()
        return QSize(metrics.horizontalAdvance(self._text) + 74, 30)

    def _step(self):
        self._phase += 0.35
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        accent = VIOLET if self._state == CoreState.THINKING else CYAN

        pill = QRectF(0.5, 0.5, w - 1, h - 1)
        p.setPen(QPen(_c(*accent, 80), 1.0))
        p.setBrush(_c(*accent, 18))
        p.drawRoundedRect(pill, h / 2.0, h / 2.0)

        icon_c = QPointF(h * 0.80, h / 2.0)
        icon_color = _c(*WHITE_CYAN, 235)
        pen = QPen(icon_color, 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)

        if self._state == CoreState.IDLE:
            # Hollow ring: at rest.
            p.drawEllipse(icon_c, 5.0, 5.0)
        elif self._state == CoreState.LISTENING:
            # Level bars: incoming audio.
            for k in range(3):
                bar = 3.0 + 5.0 * abs(math.sin(self._phase + k * 1.3))
                x = icon_c.x() - 5 + k * 5
                p.drawLine(QPointF(x, icon_c.y() - bar), QPointF(x, icon_c.y() + bar))
        elif self._state == CoreState.THINKING:
            # Spinning arc: processing.
            rect = QRectF(icon_c.x() - 6, icon_c.y() - 6, 12, 12)
            p.drawArc(rect, int(-self._phase * 600) % (360 * 16), 250 * 16)
        else:
            # Radiating arcs: speaking.
            p.setBrush(icon_color)
            p.drawEllipse(QPointF(icon_c.x() - 5, icon_c.y()), 1.8, 1.8)
            p.setBrush(Qt.BrushStyle.NoBrush)
            pulse = 0.5 + 0.5 * math.sin(self._phase * 1.5)
            for k, radius in enumerate((5.0, 9.0)):
                alpha = 235 if k == 0 else int(90 + 145 * pulse)
                p.setPen(QPen(_c(*WHITE_CYAN, alpha), 1.5))
                rect = QRectF(
                    icon_c.x() - 5 - radius, icon_c.y() - radius,
                    radius * 2, radius * 2,
                )
                p.drawArc(rect, -50 * 16, 100 * 16)

        p.setPen(_c(*WHITE_CYAN, 235))
        p.setFont(make_font(8, spacing=1.8))
        p.drawText(
            QRectF(h * 1.45, 0, w - h * 1.45 - 10, h),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self._text,
        )
