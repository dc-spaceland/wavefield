#!/usr/bin/env python3
"""Wavefield v0.37 — a quiet, original audio-reactive OpenGL visualizer.

Ubuntu/PipeWire: captures the default output's monitor with parec.
No audio is recorded to disk or sent over a network.
Run --demo to try the renderer without an audio source.
"""
from __future__ import annotations

import argparse
import faulthandler
import math
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass

from app_identity import APP_WM_CLASS, icon_path

# SDL and the independent Tk settings window advertise the same launcher
# identity, so X11/XWayland desktops group both under the Wavefield icon.
os.environ["SDL_VIDEO_X11_WMCLASS"] = APP_WM_CLASS
os.environ["SDL_VIDEO_WAYLAND_WMCLASS"] = "wavefield"
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEODRIVER", "x11")
# Never let SDL minimize a fullscreen visualization just because another
# window or monitor receives keyboard focus. Set before SDL video init.
os.environ["SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS"] = "0"

import moderngl as gl
import numpy as np
import pygame

from palettes import (BAND_KEYS, DEFAULT_PALETTE, WAVE_TONES, GRID_TONES,
                      default_palette, validated_palette, shade_tones, rgb)
from app_config import SPIN_REST_DEFAULT, SPIN_SPEED_DEFAULT, SPIN_DURATION_RANGE, GEOMETRIES

RATE = 48_000
CHUNK = 512
HISTORY = 4096
WAVE_POINTS = 512
PROFILE_U = np.linspace(0, 1, WAVE_POINTS, dtype="f4")
EDGE_WINDOW = np.minimum(1, np.minimum(PROFILE_U, 1 - PROFILE_U) / 0.09)
EDGE_WINDOW = EDGE_WINDOW**2 * (3 - 2 * EDGE_WINDOW)
HEIGHT_SCALE = 1.70
STAMP_HZ = 30
STAMP_ROWS = 512
WAVE_Z = 2.1
APPROACH_WIDTH = 4.2
SCROLL_SPEED = 2.8
FAR_Z = -42.0
NEAR_Z = 10.0
VERSION = "0.37.0"
# Closed geometries share the same evenly spaced spectrum lanes.
CYLINDER_RADIUS = 4.15
CYLINDER_RELIEF = 2.40
CYLINDER_HEIGHT_RESPONSE = 0.35
CYLINDER_LANE_SCALE = 24.0 / 21.0
MAX_ROLL = math.radians(24.0)
WOBBLE_EDGE_BANDS = 4   # only the extreme low/high ends of the 21-lane spectrum
WOBBLE_REST = 1.25     # let each accent breathe before accepting another
SPIN_CREDIT_TARGET = 3.0
FRONT_ROLL_FRACTION = 0.22
SPIN_DURATION = 5.8      # default nominal full turn
SPIN_MIN_DURATION, SPIN_MAX_DURATION = SPIN_DURATION_RANGE  # intense to quiet
SPIN_INTENSITY_SMOOTH = .48
SPIN_RATE_SMOOTH = .55
SPIN_START_DELAY = 3.0  # establish normal banking before the first turn
SPIN_REST = SPIN_REST_DEFAULT  # default minimum time from turn end to next start
SPIN_LAG = math.radians(40.0)  # extra twist behind the leading live cross-section
RIPPLE_SPEED = 10.5       # world units/second, independently of grid scroll
RIPPLE_HEAD_SIGMA = 0.095  # compact, brilliant spot
RIPPLE_TRAIL = 1.65        # fading tail behind the head, in world units
RIPPLE_DISTANCE = NEAR_Z - WAVE_Z
IMPACT_TRAVEL_TIME = RIPPLE_DISTANCE / RIPPLE_SPEED
IMPACT_DURATION = 0.27
RIPPLE_LIFETIME = max((RIPPLE_DISTANCE + RIPPLE_TRAIL) / RIPPLE_SPEED,
                      IMPACT_TRAVEL_TIME + IMPACT_DURATION)
RIPPLE_SAMPLES = 512
AFTERGLOW_LIFETIME = 4.0    # seconds from spark impact
AFTERGLOW_DEPOSIT = 0.70    # time during which the passing wire is illuminated
AFTERGLOW_DISTANCE = SCROLL_SPEED * AFTERGLOW_LIFETIME
AFTERGLOW_SAMPLES = 512
SPECTRUM_FIRST_LANE = -10
SPECTRUM_LANES = 21
# A single palette shared by every stage of a spark's lifecycle.
SPECTRUM_COLORS = np.array([
    [255,118,60],    # amber bass
    [255,71,140],    # pink low mids
    [163,105,255],   # violet mids
    [72,126,255],    # electric blue upper mids
    [66,234,255],    # icy cyan treble
], dtype="f4")/255.0
# Move color anchors toward higher bands; lower lanes hold the amber hue.
SPECTRUM_COLOR_STOPS = (4, 9, 14, 18, 20)
SPECTRUM_EDGES = np.geomspace(45.0, 16000.0, SPECTRUM_LANES+1)
SPECTRUM_WINDOW = np.hanning(HISTORY).astype("f4")
SPECTRUM_BINS = np.fft.rfftfreq(HISTORY, 1 / RATE)
SPECTRUM_RANGES = np.searchsorted(SPECTRUM_BINS, SPECTRUM_EDGES)
SPECTRUM_MIN_LEVEL = 0.007
PULSE_LANE_COOLDOWN = 0.20
PULSE_LAUNCH_GAP = 0.060
PULSE_MAX_DELAY = 0.12
SYNTHETIC_OFFSET = np.arange(-HISTORY, 0)/RATE
LIGHT_SIGMA = 12.0   # Light mode, sample units at 48 kHz
LIGHT_RATE = 28.0
RAW_RATE = 34.0      # The previous Off mode's temporal response
STAMP_SPACING = SCROLL_SPEED / STAMP_HZ
VISIBLE_HISTORY_ROWS = min(STAMP_ROWS, math.ceil((WAVE_Z - FAR_Z) / STAMP_SPACING) + 1)


def make_palette_glsl() -> str:
    colors = ["vec3("+",".join(f"{float(c):.6f}" for c in rgb)+")"
              for rgb in SPECTRUM_COLORS]
    stops = SPECTRUM_COLOR_STOPS
    lines = ["uniform vec3 spectrum_palette[5] = vec3[5]("+",".join(colors)+");",
             "vec3 spectrum_color(float lane) {",
             f"    float p = clamp(lane,0.0,{SPECTRUM_LANES-1}.0);",
             f"    if (p <= {stops[0]}.0) return spectrum_palette[0];"]
    for i in range(len(colors)-1):
        lo, hi = stops[i:i+2]
        statement = f"return mix(spectrum_palette[{i}], spectrum_palette[{i+1}], clamp((p-{lo}.0)/{hi-lo}.0,0.0,1.0));"
        lines.append(f"    if (p < {hi}.0) {statement}" if i < len(colors)-2 else "    "+statement)
    return "\n".join(lines+["}"])


PALETTE_GLSL = make_palette_glsl()


# The grid, waveform and particles share one perspective camera. The wave
# samples also drive the height of the mesh, so they occupy the same space.
PROJECTION = """
uniform float aspect;
#define GEOMETRY_MODE_DECLARED
uniform float geometry_mode;
vec4 project(vec3 p) {
    vec3 eye = vec3(0.0, 4.7, 16.4);
    vec3 look = vec3(0.0, 0.9, 0.0);
    float focal = 2.32;
    if (geometry_mode > 0.5 && geometry_mode < 2.5) {
        eye = vec3(0.0, 0.0, 12.5);
        look = vec3(0.0);
        focal = geometry_mode > 1.5 ? 2.00 : 1.75;
    } else if (geometry_mode > 2.5 && geometry_mode < 3.5) {
        eye = vec3(0.0, 6.2, 21.5);
        look = vec3(0.0, 0.55, -1.5);
        focal = 2.35;
    } else if (geometry_mode > 3.5 && geometry_mode < 4.5) {
        eye = vec3(0.0, 5.2, 19.0);
        look = vec3(0.0, 0.6, -1.0);
        focal = 2.40;
    } else if (geometry_mode > 4.5) {
        eye = vec3(0.0, 13.0, 24.0);
        look = vec3(0.0, 0.0, -1.0);
        focal = 3.0;
    }
    vec3 forward = normalize(look - eye);
    vec3 right = normalize(cross(forward, vec3(0, 1, 0)));
    vec3 up = cross(right, forward);
    vec3 rel = p - eye;
    float depth = dot(rel, forward);
    return vec4(
        dot(rel, right) * focal / aspect,
        dot(rel, up) * focal,
        (100.0 + 0.5) / (100.0 - 0.5) * depth
            - 2.0 * 100.0 * 0.5 / (100.0 - 0.5), depth
    );
}
"""

GEOMETRY_GLSL = """
bool closed_geometry() {
    return (geometry_mode > 0.5 && geometry_mode < 2.5) || geometry_mode > 4.5;
}
float geometry_strength(vec2 eb) {
    return clamp(0.90*eb.x + 0.75*eb.y, 0.0, 1.0);
}
float fracture_panel(float x) {
    return clamp(floor((x+1.5)/3.0), -3.0, 3.0);
}
float fracture_mask(float x, vec2 eb) {
    float strength = geometry_strength(eb);
    float panel = fracture_panel(x);
    float local = x - 3.0*panel;
    if (abs(panel) >= 2.9 && local*panel > 0.0) return 1.0;
    return 1.0-smoothstep(0.01,0.15,strength)*smoothstep(1.50-0.24*strength, 1.50-0.12*strength, abs(local));
}
"""

FIELD = """
#ifndef GEOMETRY_MODE_DECLARED
uniform float geometry_mode;
#endif
uniform sampler2D wave_tex;
uniform sampler2D history_tex;
uniform int history_head;
uniform int history_count;
uniform float history_fraction;
uniform float wave_z;
uniform float approach_width;
uniform float height_scale;
uniform float scroll_speed;
uniform float sample_hz;
uniform int history_rows;
uniform float energy;
uniform float beat;
uniform float live_roll;
uniform float near_z;
uniform float front_roll_delta;
uniform float cylinder_radius;
uniform float cylinder_relief;
uniform float cylinder_height_response;
uniform float cylinder_lane_scale;

""" + GEOMETRY_GLSL + """
// Every effect shares this exact coordinate transform. Only the new modes
// deform the source domain; the original two paths are unchanged.
vec2 rotate_xy(vec2 p, float angle) {
    float c = cos(angle), s = sin(angle);
    return vec2(p.x*c-p.y*s, p.x*s+p.y*c);
}
vec3 rotated_row(float x, float y, float z, float angle, vec2 eb) {
    float dz = z-wave_z;
    float strength = geometry_strength(eb);
    if (geometry_mode > 0.5 && geometry_mode < 1.5) {
        float theta = x * (6.283185307179586 / 24.0) - 1.5707963267948966 + angle;
        float radius = cylinder_radius - cylinder_relief*tanh(y*cylinder_height_response);
        return vec3(radius*vec2(cos(theta),sin(theta)),z);
    }
    if (geometry_mode > 1.5 && geometry_mode < 2.5) {
        // Vortex: a funnel with a spiral pitch, plus stamp-local breathing.
        float theta = x*(6.283185307179586/24.0)-1.5707963267948966+angle
                      +0.29*dz*(1.0-0.8*exp(-abs(dz)*0.66))
                      +0.50*strength*tanh(dz*0.14)*(1.0-exp(-abs(dz)*0.8));
        float base = dz >= 0.0 ? 4.15+0.38*dz : 2.0+2.15*exp(dz*0.12);
        float radius = base*(1.0-0.20*strength)*(1.0-0.36*tanh(y*0.35));
        return vec3(radius*vec2(cos(theta),sin(theta)),z);
    }
    if (geometry_mode > 2.5 && geometry_mode < 3.5) {
        // Helix: an open ribbon with a genuinely helical leading edge,
        // wound around the horizontal axis. Music adds radial displacement.
        float theta = 0.56*x+0.20*dz;
        float radius = 1.65+0.74*strength+0.66*tanh(y*0.65);
        float taper = 0.84+0.16*exp(min(dz,0.0)*0.08);
        vec2 section = vec2(x*taper, radius*sin(theta)+0.58*y);
        return vec3(rotate_xy(section,angle), z+radius*cos(theta));
    }
    if (geometry_mode > 3.5 && geometry_mode < 4.5) {
        // Fracture: separate spectrum groups peel apart on energetic stamps;
        // a discontinuity is hidden by the matching analytic panel mask.
        float panel = fracture_panel(x);
        float local = x-3.0*panel;
        float opening = 0.53*strength;
        float tilt = 0.38*strength*sin(panel*1.77);
        vec2 section = rotate_xy(vec2(local,y),tilt)
                     + vec2(panel*(3.0+opening),1.38*strength*sin(panel*2.07));
        return vec3(rotate_xy(section,angle), z+0.58*strength*sin(panel*1.77));
    }
    if (geometry_mode > 4.5) {
        // Event Horizon: an annular plane dives into a dark central well.
        // The incoming radial spacing grows toward the seam, accelerating
        // sparks visually without altering their arrival/collision clocks.
        float theta = x*(6.283185307179586/24.0)-1.5707963267948966+angle+0.10*min(dz,0.0);
        float radius;
        float depth;
        if (dz >= 0.0) {
            radius = 5.65+0.55*dz+2.9*(1.0-exp(-dz/2.6));
            depth = wave_z+0.035*dz;
        } else {
            radius = 1.15+4.50*exp(dz*0.16);
            depth = wave_z+7.2*(exp(dz*0.23)-1.0)+0.10*dz;
        }
        radius *= 1.0-0.11*strength;
        radius *= 1.0-0.12*tanh(y*0.45);
        depth += 1.05*tanh(y*0.50);
        return vec3(radius*vec2(cos(theta),sin(theta)),depth);
    }
    return vec3(rotate_xy(vec2(x,y),angle),z);
}
float incoming_roll(float z) {
    float blend = smoothstep(wave_z, near_z, z);
    // The whole incoming grid rotates with full turns, plus a bounded
    // front-to-seam twist. Never multiply an accumulated revolution by a
    // fractional weight: that would leave the near grid permanently wound up.
    return live_roll + front_roll_delta * blend;
}

float sample_x(float x) {
    float u = clamp((x + 12.0) / 24.0, 0.0, 1.0);
    float count = float(textureSize(wave_tex, 0).x);
    return (u * (count - 1.0) + 0.5) / count;
}

vec3 live_stamp(float x) {
    return texture(wave_tex, vec2(sample_x(x), 0.5)).rgb;
}

// At the instant a row crosses the live wave, it acquires a signed height,
// energy, and beat-color stamp. Those same values advect away with the grid.
vec4 history_record(float x, int age_rows) {
    if (age_rows < 0 || age_rows >= history_count) return vec4(0.0);
    int row = (history_head - age_rows + history_rows) % history_rows;
    float v = (float(row) + 0.5) / float(history_rows);
    return texture(history_tex, vec2(sample_x(x), v));
}
vec3 history_row(float x, int age_rows) {
    return history_record(x, age_rows).rgb;
}

vec3 historical_stamp(float x, float age) {
    float frames = age * sample_hz;
    if (frames < history_fraction) {
        float blend = frames / max(history_fraction, 0.0001);
        return mix(live_stamp(x), history_row(x, 0), blend);
    }
    float rows_ago = frames - history_fraction;
    int newer = int(floor(rows_ago));
    return mix(history_row(x, newer), history_row(x, newer + 1), fract(rows_ago));
}

vec3 field_stamp(float x, float z) {
    float dz = z - wave_z;
    if (dz >= 0.0) {
        // The incoming grid bends gradually into the live waveform; exactly
        // at the crest it is the same surface as the historical terrain.
        if (dz >= approach_width) return vec3(0.0);
        return live_stamp(x) * (1.0 - smoothstep(0.0, approach_width, dz));
    }
    return historical_stamp(x, -dz / scroll_speed);
}

float surface_height(float x, float z) {
    return height_scale * field_stamp(x, z).r;
}
"""

FULL_TRIANGLE = """
#version 330
out vec2 uv;
void main() {
    uv = vec2(float((gl_VertexID << 1) & 2), float(gl_VertexID & 2));
    gl_Position = vec4(uv * 2.0 - 1.0, 0.0, 1.0);
}
"""

BACKGROUND = """
#version 330
in vec2 uv;
out vec4 frag;
void main() {
    vec2 p = (uv - vec2(0.5, 0.48)) * vec2(1.0, 1.35);
    float haze = exp(-5.0 * dot(p, p));
    vec3 c = vec3(0.002, 0.005, 0.009)
           + vec3(0.008, 0.015, 0.022) * haze;
    frag = vec4(c, 1.0);
}
"""

PRESENT = """
#version 330
uniform sampler2D frame_tex;
in vec2 uv;
out vec4 frag;
void main() { frag = texture(frame_tex, uv); }
"""

GRID_VS = """
#version 330
in vec2 in_xz;
out vec3 world;
out vec3 stamp;
out float local_x;
out float field_z;
""" + PROJECTION + FIELD + """
void main() {
    // Each historical mesh row represents a real recorded stamp, not a
    // fixed spatial resampling point. It moves with the stamp and keeps its
    // exact height/color even at the horizon and across history-ring ticks.
    float z = in_xz.y;
    float angle;
    local_x = in_xz.x;
    if (z < wave_z - 0.0001) {
        float spacing = scroll_speed / sample_hz;
        int age_row = int(round((wave_z - z) / spacing)) - 1;
        z = wave_z - (float(age_row) + history_fraction) * spacing;
        vec4 saved = history_record(local_x, age_row);
        stamp = saved.rgb;
        angle = saved.a;
    } else {
        stamp = field_stamp(local_x, z);
        angle = incoming_roll(z);
    }
    field_z = z;
    world = rotated_row(local_x, stamp.r * height_scale, z, angle, stamp.gb);
    gl_Position = project(world);
}
"""

GRID_FS = """
#version 330
uniform float scroll_offset;
uniform float geometry_mode;
uniform float cylinder_lane_scale;
uniform sampler2D ripple_tex;
uniform sampler2D afterglow_tex;
uniform float afterglow_enabled;
uniform float afterglow_distance;
uniform float ripple_enabled;
uniform float ripple_distance;
uniform int spectrum_first_lane;
uniform float wave_z;
uniform float energy;
uniform float beat;
uniform vec2 raster;
uniform vec3 grid_tones[6];
uniform vec3 seam_tones[4];
in vec3 world;
in vec3 stamp;
in float local_x;
in float field_z;
out vec4 frag;
""" + GEOMETRY_GLSL + PALETTE_GLSL + """
// Exact integral of a unit-period stripe centered at each integer.
// Its box-filtered coverage behaves continuously as projected spacing
// shrinks, instead of alternating between bright/dark subpixel lines.
vec2 stripe_integral(vec2 q, vec2 half_width) {
    vec2 r = fract(q);
    return floor(q) * (2.0 * half_width)
           + min(r, half_width) + max(r - (1.0-half_width), 0.0);
}

void main() {
    bool circular = closed_geometry();
    bool tunnel = geometry_mode > 0.5 && geometry_mode < 2.5;
    bool helix = geometry_mode > 2.5 && geometry_mode < 3.5;
    bool fracture = geometry_mode > 3.5 && geometry_mode < 4.5;
    bool horizon = geometry_mode > 4.5;
    if (fracture && fracture_mask(local_x,stamp.gb)<0.5) discard;
    float edge = circular ? 1.0 : 1.0 - smoothstep(9.0, 12.0, abs(local_x));
    // The 21 independent spectrum lanes occupy equal angles in the tunnel.
    float wire_x = circular ? local_x/cylinder_lane_scale : local_x;
    float far_fade = smoothstep(-42.0, -16.0, field_z);
    float near_fade = (tunnel || horizon) ? 1.0 : 1.0 - smoothstep(8.5, 10.0, field_z);
    float visibility = edge * far_fade * near_fade;

    // A world-space grid, not independent line segments. Analytic coverage
    // keeps the narrow lines readable even as they converge into the distance.
    vec2 coord = vec2(wire_x, field_z + scroll_offset);
    vec2 pixel = max(fwidth(coord), vec2(0.0001));
    // Thin near lines stay readable. When cells fit in only a few pixels,
    // gently remove contrast, rather than sampling an unresolved pattern.
    vec2 half_width = clamp(pixel * 0.42, vec2(0.005), vec2(0.065));
    vec2 low = coord - 0.5 * pixel;
    vec2 high = coord + 0.5 * pixel;
    vec2 coverage = clamp((stripe_integral(high, half_width) -
                           stripe_integral(low, half_width)) / pixel, 0.0, 1.0);
    coverage *= 1.0 - smoothstep(vec2(0.16), vec2(0.40), pixel);
    float line = max(coverage.x, coverage.y);

    // Shading makes signed valleys and hills legible instead of a tangle
    // of wires. With depth testing, far hills can't show through near hills.
    vec3 normal = normalize(cross(dFdx(world), dFdy(world)) + vec3(0.0, 1e-8, 0.0));
    vec3 surface_up = tunnel ? vec3(-normalize(world.xy),0.0) :
                      (horizon ? vec3(0.0,0.0,1.0) : vec3(0.0,1.0,0.0));
    if (dot(normal,surface_up) < 0.0) normal = -normal;
    float lighting = 0.35 + 0.65 * max(dot(normal, normalize(vec3(-0.45, 0.82, 0.35))), 0.0);
    if (tunnel) lighting = 0.45 + 0.55 * max(dot(normal,surface_up),0.0);
    // Gradually soften high-contrast normal facets in the distant wake,
    // without altering the shape of any stamp.
    float distant_detail = smoothstep(-40.0, -20.0, field_z);
    lighting = mix(0.73, lighting, distant_detail);
    float imprint = clamp(0.72 * abs(stamp.r) + 0.34 * stamp.g + 0.40 * stamp.b, 0.0, 1.0);
    float relief = clamp(abs(stamp.r)*1.5 + (1.0 - dot(normal,surface_up))*0.55*distant_detail, 0.0, 1.0);
    vec3 base = grid_tones[0];
    vec3 painted = mix(grid_tones[1],
                       grid_tones[2], clamp(stamp.b * 0.7, 0.0, 1.0));
    vec3 grid_color = mix(base, painted, imprint) * (0.70 + 0.30 * lighting);
    vec3 fill_color = grid_tones[3] +
        mix(grid_tones[4], grid_tones[5], imprint)
        * (0.22 + 0.78 * relief) * lighting;
    // Match the existing background precisely when the terrain fades out.
    vec2 uv = gl_FragCoord.xy / raster;
    vec2 p = (uv - vec2(0.5, 0.48)) * vec2(1.0, 1.35);
    vec3 background = vec3(0.002, 0.005, 0.009)
                    + vec3(0.008, 0.015, 0.022) * exp(-5.0 * dot(p,p));
    vec3 terrain = mix(fill_color, grid_color, line * 0.90);
    if (geometry_mode > 1.5 && geometry_mode < 2.5)
        terrain += grid_color * line * 0.28;
    if (helix) terrain += grid_color * line * 0.36;
    if (horizon) terrain *= mix(0.28,1.0,smoothstep(-20.0,-3.0,field_z));

    // The glowing trace is the contact seam ON this displaced surface.
    // Light from that seam spills into the adjoining cells and along the
    // longitudinal grid wires, making their physical connection readable.
    float dz = abs(field_z - wave_z);
    float drive = clamp(0.25 + 1.10*energy + 0.36*beat, 0.0, 1.0);
    float spill = exp(-1.30 * dz) * drive;
    float wire_spill = exp(-0.84 * dz) * drive;
    terrain += seam_tones[0] * spill;
    terrain += seam_tones[1] * wire_spill * coverage.x;
    terrain += seam_tones[2] * spill * coverage.y;
    float d_px = dz / max(fwidth(field_z), 0.0001);
    float seam_core = exp(-0.5 * d_px*d_px / 0.78);
    terrain += seam_tones[3] * seam_core * (0.67+0.33*drive);

    // Each real longitudinal grid wire corresponds to one spectrum band.
    // Sample only that lane's pulse texture row; neighboring wires remain
    // dark unless their own frequencies independently cross threshold.
    if (ripple_enabled > 0.5 && field_z >= wave_z && field_z <= wave_z+ripple_distance+0.0001) {
        float lane = floor(wire_x + 0.5) - float(spectrum_first_lane);
        vec2 dimensions = vec2(textureSize(ripple_tex,0));
        if (lane >= 0.0 && lane < dimensions.y) {
            float distance = wave_z + ripple_distance - field_z;
            float u = (clamp(distance/ripple_distance, 0.0, 1.0)*(dimensions.x-1.0)+0.5)/dimensions.x;
            vec2 pulse = texture(ripple_tex, vec2(u,(lane+0.5)/dimensions.y)).rg;
            float wire_px = abs(wire_x - floor(wire_x+0.5)) / pixel.x;
            float scale = raster.y / 1080.0;
            float core = exp(-0.5 * pow(wire_px / max(0.8, 1.65*scale), 2.0));
            float halo = exp(-0.5 * pow(wire_px / max(1.7, 3.6*scale), 2.0));
            float trail_wire = exp(-0.5 * pow(wire_px / max(0.6, 1.0*scale), 2.0));
            vec3 hue = spectrum_color(lane);
            // Every spark keeps a white-hot head with a saturated,
            // frequency-colored corona and trailing light.
            terrain += pulse.r * (vec3(2.6)*core + hue*1.10*halo);
            terrain += pulse.g * (hue*1.35*trail_wire + hue*0.31*halo);
        }
    }
    // The impact leaves a soft residual charge on the passing wire.
    // It is carried with the historical surface and fades in place,
    // rather than changing the recorded terrain or painting adjacent wires.
    if (afterglow_enabled > 0.5 && field_z < wave_z) {
        float lane = floor(wire_x + 0.5) - float(spectrum_first_lane);
        vec2 dimensions = vec2(textureSize(afterglow_tex,0));
        float distance = wave_z - field_z;
        if (lane >= 0.0 && lane < dimensions.y && distance < afterglow_distance) {
            float u = ((distance/afterglow_distance)*(dimensions.x-1.0)+0.5)/dimensions.x;
            float charge = texture(afterglow_tex,vec2(u,(lane+0.5)/dimensions.y)).r;
            float wire_px = abs(wire_x - floor(wire_x+0.5)) / pixel.x;
            float scale = raster.y / 1080.0;
            float core = exp(-0.5*pow(wire_px/max(.65,1.0*scale),2.0));
            float halo = exp(-0.5*pow(wire_px/max(1.5,3.0*scale),2.0));
            float resolved = 1.0-smoothstep(.14,.40,pixel.x);
            vec3 hue = spectrum_color(lane);
            terrain += charge * resolved * (hue*1.06*core + hue*0.40*halo);
        }
    }
    frag = vec4(mix(background, terrain, visibility), 1.0);
}
"""

WAVE_VS = """
#version 330
in vec2 in_x_side;
uniform vec2 raster;
out float side;
out float edge;
out float wave_u;
out float amplitude;
""" + PROJECTION + FIELD + """
vec4 wave_point(float x) {
    vec3 sample_value = live_stamp(x);
    return project(rotated_row(x, height_scale * sample_value.r, wave_z, live_roll, sample_value.gb));
}
void main() {
    float x = in_x_side.x;
    side = in_x_side.y;
    wave_u = clamp((x + 12.0) / 24.0, 0.0, 1.0);
    amplitude = abs(live_stamp(x).r);
    vec4 p = wave_point(x);
    vec4 l = wave_point(max(-12.0, x - 0.055));
    vec4 r = wave_point(min(12.0, x + 0.055));
    vec2 tangent = (r.xy / r.w - l.xy / l.w) * raster;
    float tangent_len = length(tangent);
    vec2 normal = tangent_len > 0.001
        ? vec2(-tangent.y, tangent.x) / tangent_len : vec2(0.0, 1.0);
    // A wide, inexpensive ribbon contains the narrow core and its aura.
    float width_px = (21.0 + 3.0 * energy + 1.5 * beat) * raster.y / 1080.0;
    p.xy += normal * side * width_px * 2.0 / raster * p.w;
    // A small depth bias prevents z-fighting with the identical surface
    // seam without lifting the waveform in world space.
    p.z -= 0.00016 * p.w;
    gl_Position = p;
    edge = closed_geometry() ? 1.0 : 1.0 - smoothstep(9.6, 12.0, abs(x));
    if (geometry_mode > 3.5 && geometry_mode < 4.5)
        edge *= fracture_mask(x,live_stamp(x).gb);
}
"""

WAVE_FS = """
#version 330
uniform float energy;
uniform float beat;
uniform sampler2D wave_tex;
uniform float electric_enabled;
uniform float surface_attached;
uniform vec3 wave_tones[5];
in float side;
in float edge;
in float wave_u;
in float amplitude;
out vec4 frag;

float gaussian(float x, float sigma) {
    return exp(-0.5 * x*x/(sigma*sigma));
}
void main() {
    float d = side * (21.0 + 3.0 * energy + 1.5 * beat);
    float drive = clamp(energy * 1.85 + beat * 0.36 + amplitude * 0.44, 0.0, 1.0);
    float core = gaussian(d, 1.12);
    float inner = gaussian(d, 3.6);
    float outer = gaussian(d, 8.2);
    vec3 light = wave_tones[0] * core * (0.83 + 0.10 * drive) * mix(1.0, 0.57, surface_attached)
               + wave_tones[1] * inner * (0.34 + 0.20 * drive)
               + wave_tones[2] * outer * (0.24 + 0.17 * drive);

    if (electric_enabled > 0.5 && drive > 0.02) {
        // The fourth channel is the unsmoothed, time-aligned waveform.
        // Its signed difference from Light is an actual high-frequency
        // electrical trace. Keep it inside the glow: no random noise or
        // jagged heights are fed into the terrain.
        float n = float(textureSize(wave_tex, 0).x);
        float u = (clamp(wave_u, 0.0, 1.0)*(n-1.0)+0.5)/n;
        vec4 sample_value = texture(wave_tex, vec2(u, 0.5));
        float delta = sample_value.a - sample_value.r;
        float gate = smoothstep(0.012, 0.12, abs(delta));
        float offset1 = clamp(delta * 48.0, -16.0, 16.0);
        float offset2 = clamp(-delta * 26.0, -12.0, 12.0);
        float arc1 = gaussian(d-offset1, 0.82) * gate;
        float arc2 = gaussian(d-offset2, 0.66) * gate;
        float corona = gaussian(d-offset1, 2.5) * gate;
        light += wave_tones[3] * (arc1 + arc2*0.35) * drive * 0.91;
        light += wave_tones[4] * corona * drive * 0.26;
    }
    float ribbon_fade = 1.0 - smoothstep(0.79, 1.0, abs(side));
    // The renderer uses additive blending; RGB is emitted light, not opacity.
    frag = vec4(light * edge * ribbon_fade, 1.0);
}
"""

IMPACT_VS = """
#version 330
in vec4 in_impact; // lane x, normalized age, power, seed
uniform vec2 raster;
uniform int spectrum_first_lane;
out float age;
out float power;
out float seed;
flat out vec3 hue;
""" + PROJECTION + FIELD + PALETTE_GLSL + """
void main() {
    float lane_x = in_impact.x;
    float x = closed_geometry() ? lane_x*cylinder_lane_scale : lane_x;
    // Read the same live stamp as the waveform ribbon. The burst remains
    // exactly on the crossing point even as the waveform and gain change.
    vec4 p = project(rotated_row(x, surface_height(x, wave_z), wave_z, live_roll, live_stamp(x).gb));
    p.z -= 0.00024 * p.w;
    gl_Position = p;
    gl_PointSize = max(12.0, 108.0 * raster.y / 1080.0);
    age = in_impact.y;
    power = in_impact.z * (closed_geometry() ? 1.0 : 1.0-smoothstep(9.6,12.0,abs(x)));
    seed = in_impact.w;
    hue = spectrum_color(lane_x-float(spectrum_first_lane));
}
"""

IMPACT_FS = """
#version 330
uniform float electric_enabled;
in float age;
in float power;
in float seed;
flat in vec3 hue;
out vec4 frag;

float rand1(float x) {
    return fract(sin(x * 127.1 + 19.19) * 43758.5453123);
}
float segment_distance(vec2 p, vec2 a, vec2 b) {
    vec2 v = b-a;
    float t = clamp(dot(p-a,v)/max(dot(v,v),1e-6),0.0,1.0);
    return length(p-a-v*t);
}
void main() {
    vec2 p = gl_PointCoord*2.0-1.0;
    float r = length(p);
    float envelope = pow(max(0.0,1.0-age),1.3);
    // A very short white flash with a tight colored bloom, not a large flare.
    float flash = exp(-age*4.5);
    vec3 light = vec3(2.4) * exp(-r*r/0.020) * flash
               + hue * 1.05 * exp(-r*r/0.11) * envelope;
    if (electric_enabled > 0.5) {
        float tick = floor(age*6.0);
        float arc = 0.0;
        float haze = 0.0;
        float tips = 0.0;
        // Seven short jagged rays, varied per impact and crackling rapidly
        // while they expand. Two short forks make the effect electrical.
        for (int i = 0; i < 7; ++i) {
            float k = seed*17.0 + float(i)*11.73;
            float angle = float(i)*0.897598 + rand1(k)*0.85;
            vec2 d = vec2(cos(angle), sin(angle));
            vec2 side = vec2(-d.y,d.x);
            float reach = (0.47+0.40*age) * (0.65+0.35*rand1(k+1.3));
            vec2 a = d*0.045;
            vec2 b = d*(reach*0.34)+side*(rand1(k+tick*2.1)-0.5)*0.16;
            vec2 c = d*(reach*0.67)+side*(rand1(k+5.2+tick*3.7)-0.5)*0.23;
            vec2 e = d*reach+side*(rand1(k+8.2+tick)-0.5)*0.15;
            float dis = min(segment_distance(p,a,b),
                            min(segment_distance(p,b,c),segment_distance(p,c,e)));
            if (i == 1 || i == 3) {
                vec2 fork = c + d*(reach*0.18) + side*(rand1(k+4.0)>.5 ? .14 : -.14);
                dis = min(dis,segment_distance(p,c,fork));
            }
            float flicker = 0.67 + 0.33*rand1(k+tick*4.4);
            arc = max(arc, exp(-0.5*pow(dis/0.032,2.0))*flicker);
            haze = max(haze, exp(-0.5*pow(dis/0.075,2.0))*flicker);
            tips = max(tips, exp(-0.5*pow(length(p-e)/0.042,2.0))*flicker);
        }
        light += (mix(hue,vec3(1.0),0.24)*1.2*arc + hue*0.97*haze
                    + mix(hue,vec3(1.0),0.50)*tips*0.45) * envelope * 1.7;
    }
    frag = vec4(light*power*(1.0-smoothstep(.85,1.0,r)), 1.0);
}
"""


PARTICLES_VS = """
#version 330
in vec3 in_pos;
in float in_alpha;
in float in_size;
in float in_lane;
uniform vec2 raster;
out float opacity;
flat out vec3 hue;
""" + PROJECTION + PALETTE_GLSL + """
void main() {
    gl_Position = project(in_pos);
    gl_PointSize = clamp(in_size * (14.0 / gl_Position.w) *
                         raster.y / 1080.0, 2.0, 18.0);
    opacity = in_alpha;
    hue = spectrum_color(in_lane);
}
"""

PARTICLES_FS = """
#version 330
in float opacity;
flat in vec3 hue;
out vec4 frag;
void main() {
    float r = length(gl_PointCoord - vec2(0.5))*2.0;
    float core = exp(-5.5*r*r);
    float haze = exp(-2.2*r*r) * (1.0-smoothstep(0.66,1.0,r));
    vec3 light = hue * haze * 0.43 + mix(hue,vec3(1.0),0.35)*core*0.80;
    // Soft, round motes with no tails or abrupt flashes.
    frag = vec4(light*opacity, 1.0);
}
"""


def source_name(explicit: str | None) -> str:
    if explicit:
        return explicit
    if not shutil.which("pactl"):
        raise RuntimeError("Install pulseaudio-utils, or use --demo.")
    result = subprocess.run(["pactl", "get-default-sink"], text=True,
                            capture_output=True, check=True)
    sink = result.stdout.strip()
    if not sink:
        raise RuntimeError("No default audio output was found.")
    return sink + ".monitor"


class AudioCapture:
    """Read a PulseAudio/PipeWire monitor into a short in-memory buffer."""

    def __init__(self, source: str):
        if not shutil.which("parec"):
            raise RuntimeError("Install pulseaudio-utils, or use --demo.")
        self.source = source
        self._pcm = np.zeros(HISTORY, dtype=np.float32)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._sequence = 0
        self.error: str | None = None
        self._proc = subprocess.Popen(
            ["parec", "--raw", "--format=float32le", f"--rate={RATE}",
             "--channels=1", "--latency-msec=25", "--client-name=Wavefield",
             "--stream-name=System audio", f"--device={source}"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        self._reader = threading.Thread(target=self._read, name="audio-reader",
                                        daemon=True)
        self._reader.start()

    def _read(self) -> None:
        try:
            assert self._proc.stdout is not None
            while not self._stop.is_set():
                data = self._proc.stdout.read(CHUNK * 4)
                if len(data) != CHUNK * 4:
                    if not self._stop.is_set():
                        assert self._proc.stderr is not None
                        detail = self._proc.stderr.read(4096).decode(
                            errors="replace").strip()
                        self.error = detail or "The audio stream ended."
                    break
                samples = np.frombuffer(data, dtype="<f4")
                samples = np.nan_to_num(samples, copy=True)
                np.clip(samples, -1, 1, out=samples)
                with self._lock:
                    self._pcm[:-CHUNK] = self._pcm[CHUNK:]
                    self._pcm[-CHUNK:] = samples
                    self._sequence += 1
        except Exception as exc:
            if not self._stop.is_set():
                self.error = str(exc)

    def snapshot(self) -> tuple[np.ndarray, int]:
        with self._lock:
            return self._pcm.copy(), self._sequence

    def close(self) -> None:
        self._stop.set()
        if self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait()
        self._reader.join(timeout=1)
        for pipe in (self._proc.stdout, self._proc.stderr):
            if pipe is not None:
                pipe.close()


@dataclass
class Features:
    wave: np.ndarray
    energy: float
    beat: float
    beat_age: float
    onset: bool
    rms: float
    raw_wave: np.ndarray | None = None  # aligned, unsmoothed sizzle source
    spectrum: np.ndarray | None = None  # raw-audio frequency-band amplitudes


def gaussian_kernel(sigma: float) -> np.ndarray:
    """Symmetric unit-gain low-pass filter: no phase shift or overshoot."""
    if sigma <= 0:
        return np.ones(1, dtype="f4")
    radius = int(math.ceil(sigma * 3.5))
    x = np.arange(-radius, radius + 1, dtype="f4")
    w = np.exp(-0.5 * (x / sigma)**2)
    return w / w.sum()


LIGHT_KERNEL = gaussian_kernel(LIGHT_SIGMA)
DEMO_KERNEL = gaussian_kernel(LIGHT_SIGMA * WAVE_POINTS / 1536)


def smooth_signal(signal: np.ndarray, kernel: np.ndarray) -> np.ndarray:
    if len(kernel) == 1:
        return signal
    radius = len(kernel) // 2
    # Reflect the edges rather than introducing artificial zero-valued ends.
    return np.convolve(np.pad(signal, radius, mode="reflect"), kernel, mode="valid")


def stamped_wave(wave: np.ndarray, gain: float) -> np.ndarray:
    """The exact visible peak heights, including the edge taper."""
    return wave * gain * EDGE_WINDOW


def peak_indices(profile: np.ndarray, limit: int = 6,
                 minimum: float = 0.12, separation: int = 14) -> list[int]:
    """Choose strongest separated positive or negative local extrema."""
    magnitude = np.abs(profile)
    candidates = np.flatnonzero(
        (magnitude[1:-1] >= magnitude[:-2]) &
        (magnitude[1:-1] > magnitude[2:]) &
        (magnitude[1:-1] >= minimum)
    ) + 1
    ordered = sorted(candidates, key=lambda i: float(magnitude[i]), reverse=True)
    selected = []
    for i in ordered:
        if all(abs(i - other) >= separation for other in selected):
            selected.append(int(i))
            if len(selected) == limit:
                break
    return selected


def spectrum_levels(pcm: np.ndarray) -> np.ndarray:
    """Log-spaced frequency lane amplitudes from original, unfiltered PCM."""
    fft = 2.0 * np.abs(np.fft.rfft(pcm[-HISTORY:] * SPECTRUM_WINDOW)) / SPECTRUM_WINDOW.sum()
    return np.array([np.linalg.norm(fft[lo:hi])
                     for lo, hi in zip(SPECTRUM_RANGES[:-1], SPECTRUM_RANGES[1:])],
                    dtype="f4")


def synthetic_pcm(t: float) -> np.ndarray:
    """Deterministic, independent note envelopes for the preview/demo only."""
    x = t + SYNTHETIC_OFFSET
    pcm = np.zeros(HISTORY)
    # Bass underneath less-frequent, staggered mid/high transients.
    for freq, floor, accent, period, phase in (
        (110, .065, .42, .56, 0), (165, .035, .10, .71, .18),
        (330, .024, .19, .83, .34), (670, .010, .14, .97, .07),
        (1193, .012, .13, .67, .41), (2483, .008, .15, 1.09, .29),
        (5197, .005, .13, .89, .57), (9407, .003, .075, 1.21, .14)):
        elapsed = ((x-phase+period*.5) % period) - period*.5
        env = floor+accent*np.exp(-(elapsed/.065)**2)
        pcm += env * np.sin(2*np.pi*freq*x)
    return np.clip(pcm, -1, 1).astype("f4")


class AudioAnalyzer:
    def __init__(self):
        self.window = np.hanning(2048).astype(np.float32)
        freq = np.fft.rfftfreq(2048, 1 / RATE)
        self.bass_bins = (freq >= 45) & (freq <= 170)
        self.bass_mean = 0.0
        self.previous_bass = 0.0
        self.peak = 0.1
        self.energy = 0.0
        self.beat = 0.0
        self.beat_age = 10.0
        self.last_beat = -10.0
        self.onset_count = 0
        self.sequence = -1
        self.wave = np.zeros(WAVE_POINTS, dtype=np.float32)
        self.raw_wave = np.zeros_like(self.wave)
        self.rms = 0.0
        self.spectrum = np.zeros(SPECTRUM_LANES, dtype="f4")

    def update(self, pcm: np.ndarray, seq: int, dt: float, now: float) -> Features:
        self.beat *= math.exp(-dt * 3.1)
        self.beat_age = min(10.0, self.beat_age + dt)
        onset = False
        if seq != self.sequence:
            self.sequence = seq
            self.spectrum = spectrum_levels(pcm)
            segment = pcm[-2048:]
            self.rms = float(np.sqrt(np.mean(segment * segment)))
            spectrum = np.abs(np.fft.rfft(segment * self.window)) / 1024
            bass = float(np.linalg.norm(spectrum[self.bass_bins]))
            if self.bass_mean == 0:
                self.bass_mean = bass
            if (self.rms > 0.003 and bass > max(0.004, self.bass_mean * 1.45)
                    and bass > self.previous_bass * 1.06
                    and now - self.last_beat > 0.28):
                onset = True
                self.onset_count += 1
                self.last_beat = now
                self.beat = 1.0
                self.beat_age = 0.0
            alpha = 1 - math.exp(-dt / 1.5)
            self.bass_mean += (bass - self.bass_mean) * alpha
            self.previous_bass = bass
            # Smooth before triggering and decimating, so small high-frequency
            # wiggles do not shift the trigger or appear as jagged terrain.
            # Keep the unfiltered segment for RMS and beat detection above.
            display = smooth_signal(pcm, LIGHT_KERNEL)[-3072:]
            valid = display[:len(display) - len(LIGHT_KERNEL)//2]
            latest = len(valid) - 1536
            crossings = np.flatnonzero((valid[:latest] <= 0) & (valid[1:latest+1] > 0))
            start = int(crossings[-1]) if crossings.size else latest
            self.peak = max(0.09, float(np.max(np.abs(valid))),
                            self.peak * math.exp(-dt / 1.1))
            positions = np.linspace(0, 1535, WAVE_POINTS)
            indices = np.arange(1536)
            wave = np.interp(positions, indices, display[start:start+1536])
            # Use the very same trigger and normalization for the unfiltered
            # Off signal; separate triggers would make the corona jump.
            raw_start = len(pcm) - len(display) + start
            raw = np.interp(positions, indices, pcm[raw_start:raw_start+1536])
            target = np.clip(wave / self.peak, -1, 1).astype(np.float32)
            raw_target = (raw / self.peak).astype(np.float32)
            self.wave += (target - self.wave) * (1 - math.exp(-dt * LIGHT_RATE))
            self.raw_wave += (raw_target - self.raw_wave) * (1 - math.exp(-dt * RAW_RATE))
            self.energy += (min(1.0, self.rms * 5.0) - self.energy) * (
                1 - math.exp(-dt * 8.0))
        return Features(self.wave, self.energy, self.beat, self.beat_age, onset, self.rms, self.raw_wave, self.spectrum)


def demo_features(t: float, last_t: float) -> Features:
    """An expressly synthetic waveform for testing, not real audio capture."""
    phase = t % 0.56
    pulse = math.exp(-phase * 6.5)
    x = np.linspace(0, 1, WAVE_POINTS, dtype=np.float32)
    envelope = 0.40 + 0.42 * pulse
    signal = envelope * (
        0.63 * np.sin(2 * np.pi * (2.8 * x - t * 0.34)) +
        0.23 * np.sin(2 * np.pi * (6.9 * x + t * 0.21)) +
        0.10 * np.sin(2 * np.pi * (12.3 * x - t * 0.18)) +
        0.08 * np.sin(2 * np.pi * (47.0 * x + t * 1.9))
    )
    pcm = synthetic_pcm(t)
    rms = float(np.sqrt(np.mean(pcm[-2048:]**2)))
    return Features(smooth_signal(signal.astype(np.float32), DEMO_KERNEL), 0.35 + pulse * 0.38,
                    pulse, phase, int(t / 0.56) != int(last_t / 0.56), rms, signal.astype("f4"),
                    spectrum_levels(pcm))


class MusicOrientation:
    """Subtle edge-frequency banking and full turns fueled by musical activity."""

    def __init__(self, spin_rng: np.random.Generator | None = None,
                 spin_rest: int = SPIN_REST, spin_speed: float = SPIN_SPEED_DEFAULT):
        self.spin_rng = spin_rng if spin_rng is not None else np.random.default_rng()
        self.spin_direction_bag: list[int] = []
        self.spin_rest = spin_rest
        self.spin_speed = spin_speed
        self.last_spin_finished = None
        self.time = None
        self.drive = 0.0
        self.rms_slow = 0.0
        self.rms_fast = 0.0
        self.previous_rms = 0.0
        self.previous_spectrum = np.zeros(SPECTRUM_LANES, dtype="f4")
        self.end_fast = np.zeros(2)
        self.end_slow = np.zeros(2)
        self.swell_armed = True
        self.previous_onset = False
        self.last_beat = None
        self.beat_period = None
        self.beat_intervals = 0
        self.last_wobble = -math.inf
        self.lean = 0.0
        self.bank = 0.0
        self.bank_velocity = 0.0
        self.angle = 0.0
        self.front_delta = 0.0
        self.spin_started = None
        self.spin_direction = 1
        self.spin_duration = SPIN_DURATION / spin_speed  # nominal estimate at launch
        self.spin_intensity = 0.0
        self.spin_progress = 0.0
        self.spin_rate = spin_speed / SPIN_DURATION
        self.spin_tempo_scale = 1.0
        self.turn_offset = 0.0
        self.next_spin = math.inf
        self.spin_count = 0
        self.spin_credit = 0.0
        self.activity = 0.0
        self.manual_spin = False

    def configure_spin(self, rest: int, speed: float):
        """Update settings without restarting a turn or touching history."""
        if rest != self.spin_rest:
            self.spin_rest = rest
            if self.last_spin_finished is not None and self.spin_started is None:
                # Recalculate an already-running cooldown from the actual
                # end of the previous turn, rather than starting a new timer.
                self.next_spin = self.last_spin_finished + rest
        self.spin_speed = speed

    def spin_wait(self):
        """Minimum remaining rest, using animation time (not wall time)."""
        if self.spin_started is not None or self.time is None or not math.isfinite(self.next_spin):
            return 0.0
        return max(0.0,self.next_spin-self.time)

    def choose_spin_direction(self) -> int:
        # Shuffle each balanced pair independently. Both directions are
        # guaranteed within two turns, while same-direction doubles remain
        # possible across pairs (but never a frustrating long streak).
        if not self.spin_direction_bag:
            self.spin_direction_bag = self.spin_rng.permutation([-1, 1]).tolist()
        return self.spin_direction_bag.pop()

    def intensity_duration(self) -> float:
        # Smooth musical intensity spans the timing range; keep any tempo
        # alignment bias latched at launch rather than quantizing mid-turn.
        return SPIN_MAX_DURATION-(SPIN_MAX_DURATION-SPIN_MIN_DURATION)*self.spin_intensity

    def request_spin(self):
        """Manual visual test; never interrupt an ongoing full revolution."""
        if self.spin_started is None:
            self.manual_spin = True

    def advance(self, t: float, f: Features, enabled: bool = True) -> float:
        spectrum = (np.maximum(f.spectrum,0.0) if f.spectrum is not None
                    else np.zeros(SPECTRUM_LANES, dtype="f4"))
        ends = np.array([np.linalg.norm(spectrum[:WOBBLE_EDGE_BANDS]),
                         np.linalg.norm(spectrum[-WOBBLE_EDGE_BANDS:])])
        if self.time is None or t < self.time or t - self.time > 0.75:
            manual = self.manual_spin
            direction_bag = self.spin_direction_bag
            self.__init__(self.spin_rng,self.spin_rest,self.spin_speed)
            self.spin_direction_bag = direction_bag
            self.manual_spin = manual
            self.time = t
            self.rms_slow = self.rms_fast = self.previous_rms = f.rms
            self.previous_spectrum = spectrum.copy()
            self.end_fast = ends.copy()
            self.end_slow = ends.copy()
            self.next_spin = t + SPIN_START_DELAY
            return self.angle
        dt = t - self.time
        if dt <= 0:
            return self.angle
        self.time = t
        gate = min(1.0, max(0.0, (f.rms - .002) / .012))
        target = gate*min(1.0,max(0.0,.9*f.energy+1.8*f.rms+.25*f.beat)) if enabled else 0.0
        self.drive += (target-self.drive)*(1.0-math.exp(-dt/.75))

        # Only a rising, dominant extreme bass or treble group can initiate
        # a wobble. Center lanes, overall loudness and ordinary beats never
        # steer the bank. Normalization compares each end with its own recent
        # baseline so a naturally loud bass end doesn't monopolize the tilt.
        old_fast = self.end_fast.copy()
        self.end_fast += (ends-self.end_fast)*(1.0-math.exp(-dt/.12))
        excess = np.maximum(0.0,(self.end_fast-self.end_slow)/(self.end_slow+.012))
        strength = excess*np.minimum(1.0,self.end_fast/.032)
        self.end_slow += (ends-self.end_slow)*(1.0-math.exp(-dt/2.6))
        dominant = int(np.argmax(strength))
        difference = float(strength[dominant]-strength[1-dominant])
        if (enabled and gate > .25 and self.spin_started is None and
                t-self.last_wobble >= WOBBLE_REST and
                self.end_fast[dominant] > old_fast[dominant]+.00002 and
                strength[dominant] >= .32 and difference >= .23):
            # A positive roll lowers the left side of the world-space seam.
            direction = 1 if dominant == 0 else -1
            magnitude = MAX_ROLL*(.38+.62*min(1.0,difference/1.4))
            self.lean = direction*magnitude
            self.last_wobble = t
        self.lean *= math.exp(-dt/(1.8 if enabled and gate > .2 else .52))

        # A spin has its own trigger, independent of wobble. Learn both
        # loudness changes and spectral flux; counting actual beat events
        # additionally makes turns reliable even in heavily compressed songs
        # whose loudness and bass peaks barely vary.
        relative = max(0.0,(f.rms-self.rms_slow)/(self.rms_slow+.018))
        self.rms_fast += (f.rms-self.rms_fast)*(1.0-math.exp(-dt/.24))
        lift = (self.rms_fast-self.rms_slow)/(self.rms_slow+.018)
        self.rms_slow += (f.rms-self.rms_slow)*(1.0-math.exp(-dt/3.2))
        rms_step = abs(f.rms-self.previous_rms)/(f.rms+self.previous_rms+.016)
        spectral_flux = float(np.sum(np.maximum(spectrum-self.previous_spectrum,0.0)) /
                              (np.sum(spectrum)+np.sum(self.previous_spectrum)+.025))
        self.previous_rms = f.rms
        self.previous_spectrum = spectrum.copy()
        change_rate = max(spectral_flux,.65*rms_step)/max(dt,.008)
        change = min(1.0,max(0.0,(change_rate-.23)/1.35))
        self.activity += (change-self.activity)*(1.0-math.exp(-dt/.32))
        # A separate intensity envelope controls velocity but never changes
        # the bank, the music-driven spin trigger, or its configured rest.
        # Sustained energy contributes most; transient activity adds lift.
        intensity = gate*min(1.0,max(0.0,.60*f.energy+.24*min(1.0,5*f.rms)
                                             +.12*self.activity+.04*f.beat))
        self.spin_intensity += (intensity-self.spin_intensity)*(1.0-math.exp(-dt/SPIN_INTENSITY_SMOOTH))

        new_beat = f.onset and not self.previous_onset and f.rms >= .009
        self.previous_onset = f.onset
        if new_beat:
            if self.last_beat is not None:
                interval = t-self.last_beat
                if .28 <= interval <= 1.35:
                    self.beat_period = interval if self.beat_period is None else .78*self.beat_period+.22*interval
                    self.beat_intervals += 1
                elif interval > 1.8:
                    self.beat_period = None
                    self.beat_intervals = 0
            self.last_beat = t
        swell = self.swell_armed and lift > .35 and f.rms >= .018
        if swell:
            self.swell_armed = False
        elif lift < .12:
            self.swell_armed = True

        if not enabled:
            self.spin_credit = 0.0
            self.manual_spin = False
        elif gate > .25 and self.spin_started is None:
            # Charge comes from musical change, never elapsed wall time.
            # Typical repeating beats alone earn a turn after several beats.
            # Integrate large spectral changes directly as well as their
            # smoothed activity, so syncopated music without bass onsets
            # charges a turn in a few bars rather than tens of seconds.
            flux_charge = min(.18,.45*max(0.0,spectral_flux-.23*dt))
            earned = dt*1.30*max(0.0,self.activity-.07) + flux_charge + (.62 if new_beat else 0.0)
            self.spin_credit = min(SPIN_CREDIT_TARGET*1.25,max(0.0,
                self.spin_credit+earned-(.10*dt if earned <= .001 else 0.0)))
        elif gate <= .25:
            self.spin_credit = max(0.0,self.spin_credit-.8*dt)

        turn = 0.0
        lag = 0.0
        if self.spin_started is not None:
            # Integrate a gently changing phase rate, not elapsed time
            # divided by a fixed duration. Exact exponential integration of
            # the rate smoother avoids jumps and remains stable across FPS.
            duration = min(SPIN_MAX_DURATION,max(SPIN_MIN_DURATION,
                           self.intensity_duration()*self.spin_tempo_scale))
            target_rate = self.spin_speed/duration
            old_rate = self.spin_rate
            decay = math.exp(-dt/SPIN_RATE_SMOOTH)
            self.spin_rate = target_rate+(old_rate-target_rate)*decay
            self.spin_progress = min(1.0,self.spin_progress + target_rate*dt +
                                     (old_rate-target_rate)*SPIN_RATE_SMOOTH*(1.0-decay))
            u = self.spin_progress
            if u >= 1.0-1e-9:
                self.turn_offset += self.spin_direction*math.tau
                self.spin_started = None
                self.last_spin_finished = t
                self.next_spin = t + self.spin_rest
            else:
                eased = u*u*(3.0-2.0*u)
                turn = self.spin_direction*math.tau*eased
                lag = -self.spin_direction*SPIN_LAG*math.sin(math.pi*u)**2
        else:
            # Same slow critically damped spring; no free-running wobble.
            omega = 2.45
            delta = self.bank-self.lean
            temp = (self.bank_velocity+omega*delta)*dt
            damping = math.exp(-omega*dt)
            self.bank = self.lean+(delta+temp)*damping
            self.bank_velocity = (self.bank_velocity-omega*temp)*damping
            accent = new_beat or swell or change >= .18
            strong_beat = new_beat and relative >= .45
            charged = self.spin_credit >= SPIN_CREDIT_TARGET and accent
            ready = t >= self.next_spin and gate > .25 and (charged or strong_beat or swell)
            if enabled and (ready or self.manual_spin):
                # Choose the direction once at launch, independently of
                # bass/treble bank momentum. Never reverse mid-revolution.
                self.spin_direction = self.choose_spin_direction()
                base_duration = self.intensity_duration()
                duration = base_duration
                if (self.beat_period and self.beat_intervals >= 2 and
                        t-self.last_beat <= 2.5*self.beat_period):
                    duration = max(1,round(duration/self.beat_period))*self.beat_period
                nominal = min(SPIN_MAX_DURATION,max(SPIN_MIN_DURATION,duration))
                self.spin_tempo_scale = nominal/base_duration
                self.spin_duration = nominal/self.spin_speed
                self.spin_progress = 0.0
                self.spin_rate = 1.0/self.spin_duration
                self.spin_started = t
                self.spin_count += 1
                self.spin_credit = 0.0
                self.manual_spin = False
                self.bank_velocity = 0.0
        # Unwrapped angles remain immutable in the history stamps. The GPU
        # uses their periodic equivalents, avoiding a jump at a full turn.
        self.angle = self.turn_offset+self.bank+turn
        self.front_delta = -(1.0-FRONT_ROLL_FRACTION)*self.bank+lag
        return self.angle


def rotate_cross_section(x: float, y: float, angle: float) -> tuple[float, float]:
    c, s = math.cos(angle), math.sin(angle)
    return x*c-y*s, x*s+y*c


def cylinder_cross_section(x: float, y: float, angle: float) -> tuple[float, float]:
    """CPU counterpart of the exact GLSL tunnel mapping (for mote births)."""
    theta = x * (math.tau / 24.0) - math.pi/2 + angle
    radius = CYLINDER_RADIUS - CYLINDER_RELIEF*math.tanh(y*CYLINDER_HEIGHT_RESPONSE)
    return radius*math.cos(theta), radius*math.sin(theta)


def geometry_point(x: float, y: float, z: float, angle: float, energy: float,
                   beat: float, mode: int) -> tuple[float, float, float]:
    """CPU equivalent of rotated_row; mote births use the actual seam."""
    dz = z-WAVE_Z
    strength = min(1.,max(0.,.90*energy+.75*beat))
    if mode == 1:
        return (*cylinder_cross_section(x,y,angle),z)
    if mode == 2:
        theta = (x*math.tau/24-math.pi/2+angle+.29*dz*(1-.8*math.exp(-abs(dz)*.66))
                 +.50*strength*math.tanh(dz*.14)*(1-math.exp(-abs(dz)*.8)))
        base = 4.15+.38*dz if dz>=0 else 2.0+2.15*math.exp(dz*.12)
        radius = base*(1-.20*strength)*(1-.36*math.tanh(y*.35))
        return (radius*math.cos(theta),radius*math.sin(theta),z)
    if mode == 3:
        theta = .56*x+.20*dz
        radius = 1.65+.74*strength+.66*math.tanh(y*.65)
        taper = .84+.16*math.exp(min(dz,0)*.08)
        return (*rotate_cross_section(x*taper,radius*math.sin(theta)+.58*y,angle),
                z+radius*math.cos(theta))
    if mode == 4:
        panel = min(3,max(-3,math.floor((x+1.5)/3)))
        u,v = rotate_cross_section(x-3*panel,y,.38*strength*math.sin(panel*1.77))
        u += panel*(3+.53*strength)
        v += 1.38*strength*math.sin(panel*2.07)
        return (*rotate_cross_section(u,v,angle),z+.58*strength*math.sin(panel*1.77))
    if mode == 5:
        theta = x*math.tau/24-math.pi/2+angle+.10*min(dz,0)
        if dz>=0:
            radius=5.65+.55*dz+2.9*(1-math.exp(-dz/2.6))
            depth=WAVE_Z+.035*dz
        else:
            radius=1.15+4.50*math.exp(dz*.16)
            depth=WAVE_Z+7.2*(math.exp(dz*.23)-1)+.10*dz
        radius *= (1-.11*strength)*(1-.12*math.tanh(y*.45))
        depth += 1.05*math.tanh(y*.5)
        return (radius*math.cos(theta),radius*math.sin(theta),depth)
    return (*rotate_cross_section(x,y,angle),z)


def closed_geometry(mode: int) -> bool:
    return mode in (1,2,5)


class WaveHistory:
    """Fixed-rate circular history of the height, color and orientation of each row."""

    def __init__(self):
        self.rows = np.zeros((STAMP_ROWS, WAVE_POINTS, 3), dtype="f4")
        self.current = np.zeros((WAVE_POINTS, 3), dtype="f4")
        self.rolls = np.zeros(STAMP_ROWS, dtype="f8")
        self.current_roll = 0.0
        self.head = -1
        self.count = 0
        self.tick = None
        self.previous_t = None
        self.fraction = 0.0

    def advance(self, t: float, f: Features, gain: float, roll: float = 0.0) -> list[int]:
        """Return only the changed texture rows; leave older stamps untouched."""
        current = np.column_stack((
            stamped_wave(f.wave, gain),
            np.full(WAVE_POINTS, f.energy, dtype="f4"),
            np.full(WAVE_POINTS, f.beat, dtype="f4"),
        )).astype("f4")
        tick = math.floor(t * STAMP_HZ + 1e-7)
        self.fraction = max(0.0, t * STAMP_HZ - tick)
        changed = []
        if self.tick is None or t < self.previous_t or t - self.previous_t > 0.75:
            # Do not invent historical data across a long interruption.
            self.head = -1
            self.count = 0
            self.tick = tick - 1
            self.previous_t = t
            self.current = current.copy()
            self.current_roll = roll
        for i in range(self.tick + 1, tick + 1):
            blend = np.clip((i / STAMP_HZ - self.previous_t) /
                            max(t - self.previous_t, 1e-6), 0, 1)
            self.head = (self.head + 1) % STAMP_ROWS
            self.rows[self.head] = self.current * (1 - blend) + current * blend
            self.rolls[self.head] = self.current_roll * (1 - blend) + roll * blend
            self.count = min(STAMP_ROWS, self.count + 1)
            changed.append(self.head)
        self.tick = tick
        self.previous_t = t
        self.current = current
        self.current_roll = roll
        return changed


class SpectrumPulses:
    """Independent threshold crossings launch sparse pulses on frequency lanes."""

    def __init__(self):
        self.events: list[tuple[float, int, float]] = []
        self.arrivals: list[tuple[float, float]] = []  # x, power; one per new collision
        self.arrived_events: list[tuple[float, int, float]] = [] # exact arrival time, lane, power
        self.last_time: float | None = None
        self.previous = np.zeros(SPECTRUM_LANES, dtype="f4")
        self.baseline = np.zeros_like(self.previous)
        self.armed = np.ones(SPECTRUM_LANES, dtype=bool)
        self.last_launch = np.full(SPECTRUM_LANES, -10.0)
        self.next_launch = -10.0
        self.distance = np.linspace(0.0, RIPPLE_DISTANCE, RIPPLE_SAMPLES, dtype="f4")
        # Independent head and tail intensities for each grid line.
        self.profile = np.zeros((SPECTRUM_LANES, RIPPLE_SAMPLES, 2), dtype="f4")

    def advance(self, t: float, f: Features) -> np.ndarray:
        if self.last_time is not None and t < self.last_time:
            self.__init__()
        previous_time = self.last_time
        self.arrivals = []
        self.arrived_events = []
        if self.last_time is None or t > self.last_time:
            dt = 1/30 if self.last_time is None else min(t-self.last_time, .25)
            levels = (np.zeros(SPECTRUM_LANES, dtype="f4")
                      if f.spectrum is None or f.rms < .002 else f.spectrum)
            # Each band has an adaptive noise floor, independent hysteresis
            # and a brief retrigger cooldown. Sustained notes don't strobe.
            threshold = np.maximum(SPECTRUM_MIN_LEVEL, self.baseline*1.65)
            release = np.maximum(SPECTRUM_MIN_LEVEL*.60, self.baseline*1.12)
            self.armed |= levels < release
            crossed = self.armed & (levels >= threshold) & (levels > self.previous)
            crossed &= (t-self.last_launch >= PULSE_LANE_COOLDOWN)
            self.armed[crossed] = False
            # Adjacent FFT bands can share the same note. Keep the dominant
            # crossing per adjacent group to avoid duplicate sparks.
            candidates = np.flatnonzero(crossed)
            groups = np.split(candidates, np.flatnonzero(np.diff(candidates)>1)+1)
            strongest = [int(g[np.argmax(levels[g])]) for g in groups if len(g)]
            strongest.sort(key=lambda lane: float(levels[lane]/threshold[lane]), reverse=True)
            # Preserve independence even on broadband transients: briefly
            # stagger accepted crossings, and drop excess simultaneous ones
            # rather than queueing a delayed wall of light.
            for lane in strongest:
                when = max(t, self.next_launch)
                if when-t > PULSE_MAX_DELAY + 1e-8:
                    break
                power = .84 + .16*min(1.0, float(levels[lane]/max(threshold[lane]*2, 1e-6)))
                self.events.append((when, lane, power))
                self.last_launch[lane] = when
                self.next_launch = when+PULSE_LAUNCH_GAP
            alpha = 1-math.exp(-dt/1.25)
            self.baseline += (levels-self.baseline)*alpha
            self.previous[:] = levels
            self.last_time = t
        # Report a collision exactly once, even if render() is called
        # repeatedly at the same timestamp. Ignore stale impacts after a
        # long pause rather than emitting a backlog of invisible motes.
        if previous_time is not None and t > previous_time:
            for when, lane, power in self.events:
                arrival = when + IMPACT_TRAVEL_TIME
                if previous_time < arrival <= t and t-arrival < IMPACT_DURATION:
                    self.arrivals.append((SPECTRUM_FIRST_LANE+lane, power))
                    self.arrived_events.append((arrival,lane,power))
        self.events = [(when, lane, power) for when, lane, power in self.events
                       if t-when < RIPPLE_LIFETIME]
        self.profile.fill(0)
        for when, lane, power in self.events:
            if t < when:
                continue
            center = (t-when)*RIPPLE_SPEED
            behind = center-self.distance
            head = np.where(np.abs(behind) < 3*RIPPLE_HEAD_SIGMA,
                            np.exp(-.5*(behind/RIPPLE_HEAD_SIGMA)**2), 0.0)
            # The tail is exclusively behind the moving head, fading to
            # zero before the next wire segment. No glow ahead of it.
            tail = np.where((behind >= 0) & (behind < RIPPLE_TRAIL),
                            .84*np.exp(-np.maximum(behind,0)/.58)
                            * np.clip(1-behind/RIPPLE_TRAIL,0,1), 0.0)
            np.maximum(self.profile[lane,:,0], head*power, out=self.profile[lane,:,0])
            np.maximum(self.profile[lane,:,1], tail*power, out=self.profile[lane,:,1])
        return self.profile


    def impacts(self, t: float) -> np.ndarray:
        """Analytic seam collisions, each tied to exactly one accepted pulse."""
        data = []
        for launch, lane, power in self.events:
            age = (t-launch-IMPACT_TRAVEL_TIME)/IMPACT_DURATION
            if -1e-7 <= age < 1.0:
                age = max(0.0, age)
                x = SPECTRUM_FIRST_LANE+lane
                seed = (launch*13.7 + lane*3.19) % 97.0
                data.append((x, age, power, seed))
        return np.asarray(data, dtype="f4").reshape(-1,4)


class ImpactAfterglow:
    """Residual light deposited on the scrolling grid by spark collisions."""

    def __init__(self):
        self.events: list[tuple[float,int,float]] = []
        self.last_time: float | None = None
        self.distance = np.linspace(0,AFTERGLOW_DISTANCE,AFTERGLOW_SAMPLES,dtype="f4")
        self.row_age = self.distance/SCROLL_SPEED
        self.profile = np.zeros((SPECTRUM_LANES,AFTERGLOW_SAMPLES),dtype="f4")

    def advance(self, t: float, arrivals: tuple | list = ()) -> np.ndarray:
        if self.last_time is not None and t < self.last_time:
            self.events.clear()
        self.last_time = t
        for event in arrivals:
            if event not in self.events:
                self.events.append(event)
        self.events = [(when,lane,power) for when,lane,power in self.events
                       if 0.0 <= t-when < AFTERGLOW_LIFETIME]
        self.profile.fill(0)
        for when,lane,power in self.events:
            age = t-when
            # A world-space grid row at distance d passed the waveform
            # d/SCROLL_SPEED seconds ago. Light it only if it crossed
            # during the short deposition interval after this collision.
            stamp_age = age-self.row_age
            rise = np.clip(stamp_age/.065,0,1)
            fall = np.clip(1-stamp_age/AFTERGLOW_DEPOSIT,0,1)
            rise = rise*rise*(3-2*rise)
            fall = fall*fall*(3-2*fall)
            fade_end = min(1.0,max(0.0,(AFTERGLOW_LIFETIME-age)/.85))
            decay = math.exp(-age/1.8)*fade_end**2*(3-2*fade_end)
            charge = power*rise*fall*decay
            np.maximum(self.profile[lane],charge,out=self.profile[lane])
        return self.profile


class ParticleField:
    """Sparse, soft floating motes born exclusively at grid-spark impacts."""

    def __init__(self):
        self.rng = np.random.default_rng(22)
        self.n = 72
        self.pos = np.zeros((self.n, 3), dtype="f4")
        self.birth = np.zeros_like(self.pos)
        self.velocity = np.zeros_like(self.pos)
        self.life = np.zeros(self.n, dtype="f4")
        self.max_life = np.ones(self.n, dtype="f4")
        self.size = np.zeros(self.n, dtype="f4")
        self.lane = np.zeros(self.n, dtype="f4")
        self.phase = np.zeros(self.n, dtype="f4")
        self.hue_phase = np.zeros(self.n, dtype="f4")

    def trajectory(self, age: np.ndarray) -> np.ndarray:
        # Slow, continuous airy drift, not a ballistic trajectory. The
        # sinusoid begins at zero offset and is differentiable in time.
        a = np.maximum(age, 0.0)
        xyz = self.birth + self.velocity*a[:,None]
        xyz[:,0] += 0.24*(np.sin(self.phase+0.56*a)-np.sin(self.phase))
        xyz[:,1] += 0.12*(np.sin(self.phase+0.72*a)-np.sin(self.phase))
        xyz[:,2] += 0.14*(np.cos(self.phase+0.49*a)-np.cos(self.phase))
        return xyz

    def update(self, dt: float, now: float, wave_z: float, features: Features,
               gain: float = 1.0, arrivals: tuple | list = (), roll: float = 0.0,
               geometry_mode: int = 0):
        self.life = np.maximum(0, self.life-dt)
        # Collisions, not peaks or bass, create the floating motes. Sample
        # the actual tapered waveform at the same x as the impact shader.
        if arrivals:
            profile = stamped_wave(features.wave, gain)
            for x, power in arrivals:
                free = np.flatnonzero(self.life <= 0)
                if not len(free):
                    break
                i = int(free[0])
                surface_x = x * CYLINDER_LANE_SCALE if closed_geometry(geometry_mode) else x
                sample = np.clip((surface_x+12.0)/24.0*(WAVE_POINTS-1),0,WAVE_POINTS-1)
                lo = int(sample)
                hi = min(lo+1,WAVE_POINTS-1)
                y = float(profile[lo]*(1-(sample-lo)) + profile[hi]*(sample-lo))*HEIGHT_SCALE
                birth = geometry_point(surface_x,y,wave_z,roll,features.energy,features.beat,geometry_mode)
                self.birth[i] = birth
                # Keep the calm behavior; the bright jagged impact is
                # separate. One soft mote per accepted spark collision.
                self.velocity[i] = (self.rng.uniform(-0.24,0.24),
                                    self.rng.uniform(0.42,0.83),
                                    self.rng.uniform(-0.85,-0.40))
                if geometry_mode in (1,2):
                    outward = np.asarray(birth[:2])/math.hypot(*birth[:2])
                    tangent = np.array((-outward[1],outward[0]))
                    self.velocity[i,:2] = -outward*(self.velocity[i,1]*0.70)+tangent*self.velocity[i,0]
                elif geometry_mode==5:
                    # Rise off the face of the disk rather than into its well.
                    self.velocity[i,2] = abs(self.velocity[i,2])
                self.life[i] = self.max_life[i] = self.rng.uniform(5.5,7.5)
                self.phase[i] = self.rng.uniform(0,2*math.pi)
                self.hue_phase[i] = self.rng.uniform(0,2*math.pi)
                self.lane[i] = x - SPECTRUM_FIRST_LANE
                self.rng.uniform(0.30,0.95) # retain the previous drift/size RNG sequence
                self.size[i] = self.rng.uniform(9.0,14.5)

        age = self.max_life-self.life
        self.pos = self.trajectory(age).astype("f4")
        # Ease in and out. Bass gently breathes the light, never the speed.
        ease_in = np.clip(age/0.24,0,1)
        ease_out = np.clip(self.life/1.8,0,1)
        fade = ease_in*ease_in*(3-2*ease_in)*ease_out*ease_out*(3-2*ease_out)
        twinkle = 0.86+0.14*np.sin(0.85*age+self.hue_phase)
        pulse = (0.76+0.24*features.beat)
        alpha = fade*twinkle*pulse
        active = self.life > 0
        return np.column_stack((self.pos[active], alpha[active],
                                self.size[active], self.lane[active])).astype("f4")


def grid_geometry() -> tuple[np.ndarray, np.ndarray]:
    # One historical vertex row per recorded stamp all the way to the
    # fade boundary. The shader advances these rows with the ring clock.
    # The encoding reserves WAVE_Z itself for the live crossing row.
    xs = np.linspace(-12, 12, WAVE_POINTS, dtype="f4")
    stamp_z = WAVE_Z - STAMP_SPACING * np.arange(VISIBLE_HISTORY_ROWS, 0, -1)
    zs = np.concatenate((
        stamp_z,
        np.linspace(WAVE_Z, WAVE_Z + APPROACH_WIDTH, 44, endpoint=False),
        np.linspace(WAVE_Z + APPROACH_WIDTH, NEAR_Z, 24),
    )).astype("f4")
    xx, zz = np.meshgrid(xs, zs)
    vertices = np.column_stack((xx.ravel(), zz.ravel())).astype("f4")
    # Degenerate triangles connect neighboring strips, with no duplicate
    # vertex data or per-frame mesh rebuild.
    indices = []
    for row in range(len(zs) - 1):
        top = np.arange(row * WAVE_POINTS, (row + 1) * WAVE_POINTS, dtype="u4")
        strip = np.column_stack((top, top + WAVE_POINTS)).ravel()
        if indices:
            indices.append(np.array([indices[-1][-1], strip[0]], dtype="u4"))
        indices.append(strip)
    return vertices, np.concatenate(indices)


class Renderer:
    def __init__(self, ctx: gl.Context, max_height: int, twist_enabled: bool = True):
        self.ctx = ctx
        self.max_height = max_height
        self.size = (0, 0)
        self.frame_texture = None
        self.depth_buffer = None
        self.framebuffer = None
        self.history = WaveHistory()
        self.orientation = MusicOrientation()
        self.twist_enabled = twist_enabled
        self._geometry = "flat"
        self.ripples = SpectrumPulses()
        self.ripple_tex = ctx.texture((RIPPLE_SAMPLES,SPECTRUM_LANES),2,dtype="f4")
        self.ripple_tex.filter = gl.LINEAR, gl.LINEAR
        self.ripple_tex.repeat_x = self.ripple_tex.repeat_y = False
        self.ripple_enabled = True
        self.afterglow = ImpactAfterglow()
        self.afterglow_tex = ctx.texture((AFTERGLOW_SAMPLES,SPECTRUM_LANES),1,dtype="f4")
        self.afterglow_tex.filter = gl.LINEAR, gl.LINEAR
        self.afterglow_tex.repeat_x = self.afterglow_tex.repeat_y = False
        self.afterglow_enabled = True
        self.wave_tex = ctx.texture((WAVE_POINTS, 1), 4, dtype="f4")
        self.history_tex = ctx.texture((WAVE_POINTS, STAMP_ROWS), 4, dtype="f4")
        self.history_tex.filter = gl.LINEAR, gl.LINEAR
        self.history_tex.repeat_x = self.history_tex.repeat_y = False
        self.wave_tex.filter = gl.LINEAR, gl.LINEAR
        self.wave_tex.repeat_x = False
        self.wave_tex.repeat_y = False
        self.bg_program = ctx.program(vertex_shader=FULL_TRIANGLE, fragment_shader=BACKGROUND)
        self.bg_vao = ctx.vertex_array(self.bg_program, [])
        self.present_program = ctx.program(vertex_shader=FULL_TRIANGLE, fragment_shader=PRESENT)
        self.present_vao = ctx.vertex_array(self.present_program, [])
        self.present_program["frame_tex"].value = 0
        self.grid_program = ctx.program(vertex_shader=GRID_VS, fragment_shader=GRID_FS)
        vertices, indices = grid_geometry()
        self.grid_vbo = ctx.buffer(vertices.tobytes())
        self.grid_ibo = ctx.buffer(indices.tobytes())
        self.grid_vao = ctx.vertex_array(self.grid_program, [(self.grid_vbo, "2f", "in_xz")],
                                         index_buffer=self.grid_ibo, index_element_size=4)
        self.wave_program = ctx.program(vertex_shader=WAVE_VS, fragment_shader=WAVE_FS)
        xv = np.repeat(np.linspace(-12, 12, WAVE_POINTS), 2)
        side = np.tile([-1, 1], WAVE_POINTS)
        self.wave_vbo = ctx.buffer(np.column_stack((xv, side)).astype("f4").tobytes())
        self.wave_vao = ctx.vertex_array(self.wave_program,
                                        [(self.wave_vbo, "2f", "in_x_side")])
        self.impact_program = ctx.program(vertex_shader=IMPACT_VS,
                                          fragment_shader=IMPACT_FS)
        # Launches are spaced by 60 ms, so at most four impacts overlap.
        self.impact_vbo = ctx.buffer(reserve=16*4*4, dynamic=True)
        self.impact_vao = ctx.vertex_array(self.impact_program,
                                           [(self.impact_vbo,"4f","in_impact")])
        self.impacts_enabled = True
        self.particle_program = ctx.program(vertex_shader=PARTICLES_VS,
                                            fragment_shader=PARTICLES_FS)
        self.particles = ParticleField()
        self.particle_time = None
        self.particle_data = np.empty((0,6), dtype="f4")
        self.particle_vbo = ctx.buffer(reserve=self.particles.n * 6 * 4, dynamic=True)
        self.particle_vao = ctx.vertex_array(self.particle_program, [
            (self.particle_vbo, "3f 1f 1f 1f", "in_pos", "in_alpha",
             "in_size", "in_lane")
        ])
        self.grid_enabled = True
        self.electric_enabled = True
        self.particles_enabled = True
        self.gain = 1.0
        self.palette = None
        self.set_palette(default_palette())

    @property
    def geometry_mode(self):
        # Shader and CPU share the ordered numeric geometry modes.
        return GEOMETRIES.index(self._geometry)

    @property
    def geometry(self):
        return self._geometry

    @geometry.setter
    def geometry(self, mode):
        if mode not in GEOMETRIES:
            raise ValueError(f"Invalid geometry: {mode}")
        if mode == self._geometry:
            return
        self._geometry = mode
        # Already airborne particles live in world space, not the grid.
        # Drop only those motes from the previous geometry; the history,
        # orientation clock, active pulses and afterglow stay untouched.
        self.particles.life.fill(0)
        self.particle_data = np.empty((0,6), dtype="f4")

    def set_palette(self, palette):
        palette = validated_palette(palette)
        if palette == self.palette:
            return
        spectrum = tuple(rgb(palette[key]) for key in BAND_KEYS)
        for program in (self.grid_program, self.impact_program, self.particle_program):
            program["spectrum_palette"].value = spectrum
        wave = shade_tones("wave", palette["wave"], WAVE_TONES)
        grid = shade_tones("grid", palette["grid"], GRID_TONES)
        self.wave_program["wave_tones"].value = wave[:5]
        self.grid_program["seam_tones"].value = wave[5:]
        self.grid_program["grid_tones"].value = grid
        self.palette = palette

    def resize(self, output: tuple[int, int]) -> None:
        w, h = output
        if w < 1 or h < 1:
            return
        max_width = round(self.max_height * 16 / 9)
        scale = min(1.0, max_width / w, self.max_height / h)
        size = (max(1, round(w * scale)), max(1, round(h * scale)))
        if self.size == size:
            return
        if self.framebuffer is not None:
            self.framebuffer.release()
            self.frame_texture.release()
            self.depth_buffer.release()
        self.frame_texture = self.ctx.texture(size, 4, dtype="f1")
        self.frame_texture.filter = gl.LINEAR, gl.LINEAR
        self.frame_texture.repeat_x = self.frame_texture.repeat_y = False
        self.depth_buffer = self.ctx.depth_renderbuffer(size)
        self.framebuffer = self.ctx.framebuffer([self.frame_texture], self.depth_buffer)
        self.size = size
        print(f"Render {size[0]}x{size[1]} -> output {w}x{h}", flush=True)

    def effective_effects(self):
        """The actual visibility gates, shared by rendering and Settings."""
        sparks = self.grid_enabled and self.ripple_enabled
        return dict(grid=self.grid_enabled, electric=self.electric_enabled,
                    pulses=sparks, impacts=sparks and self.impacts_enabled,
                    afterglow=sparks and self.afterglow_enabled,
                    motes=sparks and self.particles_enabled, twist=self.twist_enabled)

    def advance_history(self, t: float, f: Features) -> None:
        roll = self.orientation.advance(t, f, self.twist_enabled)
        changed = self.history.advance(t, f, self.gain, roll)
        self.ripple_tex.write(self.ripples.advance(t, f).tobytes())
        if self.particle_time is not None and t < self.particle_time:
            self.particles = ParticleField()
            self.particle_time = None
        particle_dt = 0.0 if self.particle_time is None else max(0.0,t-self.particle_time)
        # A spark collision still occurs when its decorative burst is hidden.
        # Keep the afterglow and motes independently selectable. A hidden
        # grid/spark surface cannot create visible collision effects.
        collisions = self.effective_effects()["pulses"]
        arrivals = self.ripples.arrivals if collisions else ()
        glow_arrivals = self.ripples.arrived_events if collisions else ()
        self.afterglow_tex.write(self.afterglow.advance(t,glow_arrivals).tobytes())
        self.particle_data = self.particles.update(particle_dt, t, WAVE_Z, f, self.gain, arrivals, roll,
                                                   self.geometry_mode)
        self.particle_time = t
        raw = f.wave if f.raw_wave is None else f.raw_wave
        live = np.column_stack((self.history.current, stamped_wave(raw, self.gain))).astype("f4")
        self.wave_tex.write(live.tobytes())
        for row in changed:
            # Fourth channel carries the exact angle recorded with this
            # stamp. The grid shader samples it alongside height and color.
            record = np.column_stack((self.history.rows[row],
                                      np.full(WAVE_POINTS, math.remainder(self.history.rolls[row], math.tau), dtype="f4")))
            self.history_tex.write(record.tobytes(), viewport=(0, row, WAVE_POINTS, 1))

    def render(self, output: tuple[int, int], t: float, dt: float,
               f: Features, target: gl.Framebuffer) -> None:
        if min(output) <= 0:
            return
        self.resize(output)
        ctx = self.ctx
        self.framebuffer.use()
        ctx.viewport = (0, 0, *self.size)
        ctx.disable(gl.DEPTH_TEST | gl.BLEND | gl.CULL_FACE)
        self.framebuffer.clear(depth=1.0)
        self.bg_vao.render(vertices=3)

        # The wave stays at a fixed crossing point. The grid moves from the
        # foreground through the wave and carries its historical shape away.
        wave_z = WAVE_Z
        self.advance_history(t, f)
        self.wave_tex.use(0)
        self.history_tex.use(1)
        self.ripple_tex.use(2)
        self.afterglow_tex.use(3)
        effects = self.effective_effects()
        uniforms = dict(aspect=output[0] / output[1], wave_z=wave_z,
                        geometry_mode=float(self.geometry_mode), cylinder_radius=CYLINDER_RADIUS,
                        cylinder_relief=CYLINDER_RELIEF, cylinder_height_response=CYLINDER_HEIGHT_RESPONSE,
                        cylinder_lane_scale=CYLINDER_LANE_SCALE,
                        height_scale=HEIGHT_SCALE, approach_width=APPROACH_WIDTH,
                        live_roll=math.remainder(self.history.current_roll, math.tau), near_z=NEAR_Z,
                        front_roll_delta=self.orientation.front_delta,
                        surface_attached=float(self.grid_enabled),
                        energy=f.energy, beat=f.beat,
                        electric_enabled=float(self.electric_enabled),
                        wave_tex=0, history_tex=1, raster=self.size,
                        ripple_tex=2, ripple_enabled=float(effects["pulses"]),
                        ripple_distance=RIPPLE_DISTANCE,
                        afterglow_tex=3, afterglow_enabled=float(effects["afterglow"]),
                        afterglow_distance=AFTERGLOW_DISTANCE,
                        spectrum_first_lane=SPECTRUM_FIRST_LANE,
                        scroll_offset=(t * SCROLL_SPEED) % 1.0,
                        scroll_speed=SCROLL_SPEED, sample_hz=float(STAMP_HZ),
                        history_rows=STAMP_ROWS, history_head=self.history.head,
                        history_count=self.history.count,
                        history_fraction=self.history.fraction)
        for program in (self.grid_program, self.wave_program, self.particle_program, self.impact_program):
            for k, v in uniforms.items():
                if k in program:
                    program[k].value = v

        if self.grid_enabled:
            ctx.enable(gl.DEPTH_TEST)
            self.grid_vao.render(gl.TRIANGLE_STRIP)
            ctx.disable(gl.DEPTH_TEST)
        # The mesh owns the seam. The ribbon adds the familiar glow and
        # electric corona at the same projected points. True depth testing
        # prevents it showing through hills in front of the waveform.
        ctx.enable(gl.BLEND)
        ctx.blend_func = gl.SRC_ALPHA, gl.ONE
        if self.grid_enabled:
            ctx.enable(gl.DEPTH_TEST)
            self.framebuffer.depth_mask = False
        self.wave_vao.render(gl.TRIANGLE_STRIP)
        if self.grid_enabled:
            self.framebuffer.depth_mask = True
            ctx.disable(gl.DEPTH_TEST)
        # Impacts are rendered on top of the seam with the same depth and
        # additive-light rules. These same collisions create the motes.
        if effects["impacts"]:
            impact_data = self.ripples.impacts(t)
            if len(impact_data):
                self.impact_vbo.write(impact_data.tobytes())
                ctx.enable(gl.DEPTH_TEST | gl.PROGRAM_POINT_SIZE)
                self.framebuffer.depth_mask = False
                self.impact_vao.render(gl.POINTS, vertices=len(impact_data))
                self.framebuffer.depth_mask = True
                ctx.disable(gl.DEPTH_TEST | gl.PROGRAM_POINT_SIZE)
        particle_data = self.particle_data
        if effects["motes"] and len(particle_data):
            self.particle_vbo.write(particle_data.tobytes())
            if self.grid_enabled:
                ctx.enable(gl.DEPTH_TEST)
                self.framebuffer.depth_mask = False
            ctx.enable(gl.PROGRAM_POINT_SIZE)
            self.particle_vao.render(gl.POINTS, vertices=len(particle_data))
            ctx.disable(gl.PROGRAM_POINT_SIZE)
            if self.grid_enabled:
                self.framebuffer.depth_mask = True
                ctx.disable(gl.DEPTH_TEST)

        # A single cheap presentation pass scales the 1080p scene to the
        # monitor. No multisampled attachments or expensive 4K effect passes.
        target.use()
        ctx.viewport = (0, 0, *output)
        ctx.disable(gl.BLEND)
        self.frame_texture.use(0)
        self.present_vao.render(vertices=3)


def parse_args():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--app", action="store_true", help="desktop mode with persistent settings and separate settings window")
    p.add_argument("--fullscreen", action="store_true", help="start desktop fullscreen at native resolution (no display mode switch)")
    p.add_argument("--display", type=int, help="SDL display index (default: largest monitor)")
    p.add_argument("--source", help="override the default PulseAudio monitor source")
    p.add_argument("--list-sources", action="store_true", help="list audio sources and quit")
    p.add_argument("--demo", action="store_true", help="synthetic visual test; no audio capture")
    p.add_argument("--fps", type=int, choices=range(15, 121), default=30, metavar="15..120")
    p.add_argument("--render-height", type=int, choices=(540, 720, 900, 1080), default=1080)
    geometry = p.add_mutually_exclusive_group()
    geometry.add_argument("--flat", dest="geometry", action="store_const", const="flat",
                          help="start with the flat grid")
    geometry.add_argument("--thistledown", dest="geometry", action="store_const", const="thistledown",
                          help="start inside the circular tunnel")
    for name in GEOMETRIES[2:]:
        geometry.add_argument("--"+name, dest="geometry", action="store_const", const=name,
                              help="start with "+name.replace("-"," ")+" geometry")
    # Legacy 0.35 flag still opens the original tunnel; the 0.36 experimental
    # outside surface has been removed.
    geometry.add_argument("--cylinder", dest="geometry", action="store_const", const="thistledown",
                          help=argparse.SUPPRESS)
    p.add_argument("--preview", type=Path, help="render a synthetic PCM-driven PNG using headless EGL and quit")
    p.add_argument("--version", action="version", version=VERSION)
    return p.parse_args()


def preview(path: Path, max_height: int, geometry: str = "flat"):
    ctx = gl.create_standalone_context(require=330, backend="egl")
    renderer = Renderer(ctx, max_height)
    # Only the preview is seeded. Live spin directions remain random.
    renderer.orientation = MusicOrientation(np.random.default_rng(37))
    renderer.geometry = geometry
    output = (1920, 1080)
    tex = ctx.texture(output, 4)
    fbo = ctx.framebuffer([tex])
    # Feed the actual analyzer deterministic, deliberately jagged synthetic
    # PCM, so the preview exercises the same smoothing as live audio.
    analyzer = AudioAnalyzer()
    preview_steps = 522
    for i in range(preview_steps):
        t = i / 30
        pcm = synthetic_pcm(t)
        features = analyzer.update(pcm, i, 1 / 30, t)
        renderer.advance_history(t, features)
    renderer.render(output, t, 1 / 30, features, fbo)
    raw = fbo.read(components=3, alignment=1)
    image = pygame.image.frombytes(raw, output, "RGB", True)
    pygame.image.save(image, str(path))
    print(f"Saved {path}")
    ctx.release()


def set_window_icon():
    """Apply the application icon before SDL creates the OpenGL window."""
    path = icon_path(128)
    if path is not None:
        try:
            pygame.display.set_icon(pygame.image.load(str(path)))
        except (pygame.error, OSError) as exc:
            # Branding must not prevent an otherwise valid display startup.
            print(f"Window icon unavailable: {exc}", flush=True)


def set_fullscreen(window, full):
    # Use the same borderless desktop fullscreen transition at startup and
    # on F11. Never call display.set_mode again: the existing GL context and
    # its resources must survive a display or focus transition.
    if full:
        window.set_fullscreen(desktop=True)
    else:
        window.set_windowed()
    pygame.event.set_grab(False)
    pygame.mouse.set_visible(not full)


def drawable_size():
    # get_active reflects visibility/minimization, NOT keyboard/mouse focus.
    # A fullscreen visualization on a second monitor must keep animating
    # while the user works in another window.
    if not pygame.display.get_active():
        return None
    size = pygame.display.get_window_size()
    return size if min(size) > 0 else None


def present_frame(renderer, ctx, elapsed, dt, features):
    size = drawable_size()
    if size is None:
        return False
    renderer.render(size, elapsed, dt, features, ctx.screen)
    try:
        pygame.display.flip()
    except pygame.error:
        # A window may be minimized or hidden between the visibility check
        # and the buffer swap. Defer the next frame until it is visible again.
        # Don't swallow a real error on a still-visible drawable.
        if drawable_size() is not None:
            raise
        return False
    return True


def run(args):
    # Fatal driver/SDL errors, if any remain, should leave a diagnostic
    # Python stack on stderr rather than disappearing without explanation.
    faulthandler.enable()
    pygame.display.init()
    desktop_sizes = pygame.display.get_desktop_sizes()
    if not desktop_sizes:
        raise RuntimeError("No desktop displays found.")
    display = args.display if args.display is not None else max(
        range(len(desktop_sizes)), key=lambda i: math.prod(desktop_sizes[i]))
    if not 0 <= display < len(desktop_sizes):
        raise RuntimeError(f"Invalid display {display}. Available: {desktop_sizes}")
    pygame.display.gl_set_attribute(pygame.GL_CONTEXT_MAJOR_VERSION, 3)
    pygame.display.gl_set_attribute(pygame.GL_CONTEXT_MINOR_VERSION, 3)
    pygame.display.gl_set_attribute(pygame.GL_CONTEXT_PROFILE_MASK,
                                    pygame.GL_CONTEXT_PROFILE_CORE)
    pygame.display.gl_set_attribute(pygame.GL_MULTISAMPLEBUFFERS, 0)
    pygame.display.gl_set_attribute(pygame.GL_MULTISAMPLESAMPLES, 0)
    pygame.display.set_caption(f"Wavefield {VERSION}")
    set_window_icon()
    full = args.fullscreen
    native = desktop_sizes[display]
    window_size = (min(1280, native[0]), min(720, native[1]))
    flags = pygame.OPENGL | pygame.DOUBLEBUF | pygame.RESIZABLE
    pygame.display.set_mode(window_size, flags, display=display)
    from pygame._sdl2.video import Window
    window = Window.from_display_module()
    set_fullscreen(window, full)
    ctx = gl.create_context(require=330)
    print(f"OpenGL: {ctx.info.get('GL_RENDERER', 'unknown')}")
    print(f"Displays: {desktop_sizes}; selected {display}; FPS limit {args.fps}")
    capture = None
    renderer = None
    try:
        renderer = Renderer(ctx, args.render_height)
        renderer.geometry = getattr(args,"geometry",None) or "flat"
        if args.demo:
            print("Demo mode: synthetic waveform, no audio input.")
        else:
            src = source_name(args.source)
            capture = AudioCapture(src)
            print(f"Capturing system audio: {src}")
        print("F11 fullscreen | G grid | E electric | P motes | R spectrum pulses | C geometry | T twist | S test spin | Up/Down sensitivity | F1 stats | Q/Esc quit")
        analyzer = AudioAnalyzer()
        print("Wave/terrain smoothing: Light | Electric sizzle: Off (unfiltered audio)")
        clock = pygame.time.Clock()
        start = last = time.monotonic()
        running = True
        while running:
            now = time.monotonic()
            dt = min(0.1, max(0.001, now - last))
            elapsed = now - start
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    running = False
                elif e.type == pygame.KEYDOWN:
                    if e.key in (pygame.K_ESCAPE, pygame.K_q):
                        running = False
                    elif e.key == pygame.K_F11:
                        full = not full
                        set_fullscreen(window, full)
                    elif e.key == pygame.K_g:
                        renderer.grid_enabled = not renderer.grid_enabled
                    elif e.key == pygame.K_e:
                        renderer.electric_enabled = not renderer.electric_enabled
                    elif e.key == pygame.K_p:
                        renderer.particles_enabled = not renderer.particles_enabled
                    elif e.key == pygame.K_r:
                        renderer.ripple_enabled = not renderer.ripple_enabled
                    elif e.key == pygame.K_c:
                        renderer.geometry = GEOMETRIES[(GEOMETRIES.index(renderer.geometry)+1)%len(GEOMETRIES)]
                    elif e.key == pygame.K_t:
                        renderer.twist_enabled = not renderer.twist_enabled
                        print(f"Music twist: {'On' if renderer.twist_enabled else 'Off'}")
                    elif e.key == pygame.K_s:
                        if renderer.twist_enabled:
                            renderer.orientation.request_spin()
                    elif e.key == pygame.K_UP:
                        renderer.gain = min(2.5, renderer.gain + 0.15)
                        print(f"Wave gain: {renderer.gain:.2f}")
                    elif e.key == pygame.K_DOWN:
                        renderer.gain = max(0.15, renderer.gain - 0.15)
                        print(f"Wave gain: {renderer.gain:.2f}")
                    elif e.key == pygame.K_F1:
                        print(f"FPS: {clock.get_fps():.1f}; render {renderer.size}; "
                              f"audio RMS {analyzer.rms:.4f}; bass onsets {analyzer.onset_count}; "
                              f"spins {renderer.orientation.spin_count}; turn charge "
                              f"{renderer.orientation.spin_credit:.1f}/{SPIN_CREDIT_TARGET:.1f}; "
                              f"smoothing: Light / raw sizzle", flush=True)
            if not running:
                break
            if capture is not None:
                if capture.error:
                    raise RuntimeError(f"Audio capture failed: {capture.error}")
                pcm, seq = capture.snapshot()
                features = analyzer.update(pcm, seq, dt, elapsed)
            else:
                features = demo_features(elapsed, last - start)
            present_frame(renderer, ctx, elapsed, dt, features)
            last = now
            clock.tick(args.fps)
    finally:
        if capture is not None:
            capture.close()
        ctx.release()
        pygame.quit()


def main():
    args = parse_args()
    if args.list_sources:
        subprocess.run(["pactl", "list", "sources", "short"], check=True)
        return
    try:
        if args.preview:
            preview(args.preview, args.render_height, args.geometry or "flat")
        elif args.app:
            import sys
            from app_runtime import run_desktop
            run_desktop(sys.modules[__name__],args)
        else:
            run(args)
    except KeyboardInterrupt:
        pass
    except (RuntimeError, OSError, subprocess.CalledProcessError, pygame.error, gl.Error) as exc:
        raise SystemExit(f"Wavefield: {exc}") from exc


if __name__ == "__main__":
    main()
