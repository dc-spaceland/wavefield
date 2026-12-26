"""Desktop application controller. All SDL/GL operations stay in one process."""
from __future__ import annotations

from dataclasses import asdict
from copy import deepcopy
import faulthandler
import json
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

from app_config import Settings, SettingsStore, EFFECTS, GEOMETRIES
from audio_permissions import (AudioPermission, snap_audio_permission, startup_audio_choice,
                               audio_connect_command)

EFFECT_ATTRIBUTES = {
    "grid": "grid_enabled", "electric": "electric_enabled",
    "pulses": "ripple_enabled", "impacts": "impacts_enabled",
    "afterglow": "afterglow_enabled", "motes": "particles_enabled",
    "twist": "twist_enabled",
}

class SettingsBridge:
    """Separate settings process; asynchronous pipes never block the GL loop."""
    def __init__(self):
        self.process = None
        self.inbox = queue.SimpleQueue()
        self.outbox = None

    def open(self):
        if self.process is not None and self.process.poll() is None:
            return True
        self.inbox = queue.SimpleQueue()
        self.outbox = queue.Queue(maxsize=1)
        self.process = subprocess.Popen(
            [sys.executable, str(Path(__file__).with_name("settings_ui.py"))],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        p, incoming, outgoing = self.process, self.inbox, self.outbox
        def reader():
            try:
                for line in p.stdout:
                    try:
                        msg = json.loads(line)
                        if isinstance(msg, dict):
                            incoming.put(msg)
                    except (ValueError, TypeError):
                        pass
            except (OSError, ValueError):
                pass
            finally:
                try:
                    p.stdout.close()
                except OSError:
                    pass
        def writer():
            try:
                while p.poll() is None:
                    try:
                        msg = outgoing.get(timeout=.5)
                    except queue.Empty:
                        continue
                    if msg is None:
                        break
                    p.stdin.write(json.dumps(msg, ensure_ascii=False)+"\n")
                    p.stdin.flush()
            except (OSError, ValueError):
                pass
            finally:
                try:
                    p.stdin.close()
                except OSError:
                    pass
        threading.Thread(target=reader, daemon=True).start()
        threading.Thread(target=writer, daemon=True).start()
        return False

    def send(self, state):
        if self.process is None or self.process.poll() is not None:
            return
        # State snapshots supersede old ones. A blocked child cannot stall rendering.
        try:
            self.outbox.put_nowait(state)
        except queue.Full:
            try:
                old = self.outbox.get_nowait()
                if old and old.get("raise_window"):
                    state["raise_window"] = True
            except queue.Empty:
                pass
            try:
                self.outbox.put_nowait(state)
            except queue.Full:
                pass

    def messages(self):
        while True:
            try:
                yield self.inbox.get_nowait()
            except queue.Empty:
                return

    def close(self):
        p = self.process
        if p is None:
            return
        if p.poll() is None:
            try:
                self.outbox.put_nowait(None)
            except queue.Full:
                pass
            try:
                p.wait(timeout=.7)
            except subprocess.TimeoutExpired:
                p.terminate()
                try:
                    p.wait(timeout=.7)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
        self.process = None

class DisplayController:
    """Desktop fullscreen transitions on the original SDL OpenGL window."""
    CENTERED_MASK = 0x2FFF0000

    def __init__(self, wf, window):
        self.wf, self.window = wf, window
        self.fullscreen = False
        self.pending = None
        self.windowed_geometry = None
        self.status = ""

    def request_fullscreen(self, display: int, now: float):
        sizes = self.wf.pygame.display.get_desktop_sizes()
        if not 0 <= display < len(sizes):
            self.status = "Selected display is no longer connected."
            return
        if self.fullscreen and self.window.display_index == display:
            self.status = ""
            return
        if self.pending is None and not self.fullscreen:
            self.windowed_geometry = (tuple(self.window.position),tuple(self.window.size))
        if self.fullscreen:
            self.wf.set_fullscreen(self.window, False)
            self.fullscreen = False
        if self.window.display_index == display:
            self.wf.set_fullscreen(self.window, True)
            self.fullscreen = True
            self.pending = None
            self.status = ""
            return
        width,height = self.window.size
        dw,dh = sizes[display]
        self.window.size = (min(width,dw),min(height,dh))
        centered = self.CENTERED_MASK | display
        self.window.position = (centered,centered)
        # Wait for the X11 window manager to acknowledge the target monitor
        # before entering fullscreen; never recreate the GL context.
        self.pending = (display,now+.9)
        self.status = "Moving to the selected display…"

    def tick(self, now: float):
        if self.pending is None:
            return
        display,deadline = self.pending
        if self.window.display_index == display:
            self.wf.set_fullscreen(self.window, True)
            self.fullscreen = True
            self.pending = None
            self.status = ""
        elif now >= deadline:
            self.pending = None
            self.status = "Unable to move the window automatically. Drag it to the display and try again."

    def request_windowed(self):
        if self.pending is not None or self.fullscreen:
            self.pending = None
            if self.fullscreen:
                self.wf.set_fullscreen(self.window, False)
            self.fullscreen = False
            if self.windowed_geometry is not None:
                pos,size = self.windowed_geometry
                self.window.size = size
                self.window.position = pos
                self.windowed_geometry = None
        self.status = ""

class AudioInput:
    def __init__(self, wf):
        self.wf = wf
        self.capture = None
        self.analyzer = wf.AudioAnalyzer()
        self.mode = "system"
        self.status = "No audio input"
        self.source = ""
        self.permission_required = False
        self.permission_demo = False

    def close(self):
        if self.capture is not None:
            self.capture.close()
            self.capture = None

    def configure(self, settings, *, temporary_demo=False, demo_on_denial=False):
        self.close()
        self.analyzer = self.wf.AudioAnalyzer()
        self.mode = settings.audio_mode
        self.source = ""
        self.permission_required = False
        self.permission_demo = False
        if self.mode == "demo":
            self.status = "Synthetic demo • no audio capture"
            return
        # An explicit temporary demo must never start capture, even if the
        # permission happens to be granted while the setup dialog is closing.
        if temporary_demo or snap_audio_permission() == AudioPermission.DISCONNECTED:
            self.permission_required = True
            self.permission_demo = temporary_demo or demo_on_denial
            if self.permission_demo:
                self.mode = "demo"
                self.status = "Temporary demo • no audio capture. Retry input to enable live audio."
            else:
                self.status = "Live audio unavailable: Snap audio permission is not enabled."
            return
        try:
            if self.mode == "source":
                if not settings.source:
                    raise RuntimeError("Select an available audio source.")
                self.source = settings.source
            else:
                result = subprocess.run(["pactl","get-default-sink"],capture_output=True,
                                        text=True,check=True,timeout=2.0)
                sink = result.stdout.strip()
                if not sink:
                    raise RuntimeError("No default audio output was found.")
                self.source = sink+".monitor"
            self.capture = self.wf.AudioCapture(self.source)
            self.status = "Listening: "+self.source
        except (RuntimeError,OSError,subprocess.SubprocessError) as exc:
            self.status = f"Audio unavailable: {exc}. Choose another input or demo mode."

    def features(self, elapsed, previous, dt, real_time):
        if self.mode == "demo":
            return self.wf.demo_features(elapsed,previous)
        if self.capture is not None:
            if self.capture.error:
                self.status = "Audio disconnected: "+self.capture.error+" — choose or retry an input."
                self.close()
                self.analyzer = self.wf.AudioAnalyzer()
                # A revoked plug may terminate an active capture. Re-check
                # once on failure, not on every visualizer frame.
                if snap_audio_permission() == AudioPermission.DISCONNECTED:
                    self.permission_required = True
                    self.status = "Audio permission disconnected. Grant permission and retry input."
            else:
                pcm,seq = self.capture.snapshot()
                return self.analyzer.update(pcm,seq,dt,real_time)
        # No implicit fallback to a microphone or demo.
        return self.wf.Features(self.analyzer.wave,0.,0.,10.,False,0.,
                                self.analyzer.raw_wave,self.analyzer.spectrum)

def apply_effects(renderer, cfg):
    renderer.geometry = cfg.geometry
    for key,attr in EFFECT_ATTRIBUTES.items():
        setattr(renderer,attr,getattr(cfg,key))
    renderer.gain = cfg.gain
    renderer.max_height = cfg.render_height
    renderer.set_palette(cfg.palette)
    renderer.orientation.configure_spin(cfg.spin_rest,cfg.spin_speed)

def present_paused(wf,renderer,ctx):
    size = wf.drawable_size()
    if size is None or renderer.frame_texture is None:
        return
    ctx.screen.use()
    ctx.viewport = (0,0,*size)
    ctx.disable(wf.gl.BLEND | wf.gl.DEPTH_TEST | wf.gl.CULL_FACE)
    renderer.frame_texture.use(0)
    renderer.present_vao.render(vertices=3)
    try:
        wf.pygame.display.flip()
    except wf.pygame.error:
        if wf.drawable_size() is not None:
            raise

def run_desktop(wf,args,store=None,bridge=None):
    """Windowed by default. Persistent settings, live input swaps and control panel."""
    pg = wf.pygame
    faulthandler.enable()
    store = store or SettingsStore()
    cfg = store.load()
    if getattr(args,"geometry",None) is not None:
        cfg.update({"geometry":args.geometry})
    if args.demo:
        cfg.update({"audio_mode":"demo"})
    elif args.source:
        cfg.update({"audio_mode":"source","source":args.source})
    if args.display is not None:
        cfg.update({"target_display":args.display})
    if args.fps != 30:
        cfg.update({"fps":args.fps})
    if args.render_height != 1080:
        cfg.update({"render_height":args.render_height})
    permission_choice = startup_audio_choice(cfg.audio_mode)
    if permission_choice == "quit":
        return
    # Keep cfg's preferred input intact; the user can retry it in Settings.
    temporary_demo = permission_choice == "demo"
    bridge = bridge or SettingsBridge()
    pg.display.init()
    sizes = pg.display.get_desktop_sizes()
    if not sizes:
        pg.quit()
        raise RuntimeError("No desktop displays found.")
    # The saved target is for fullscreen, not the normal launch position.
    primary = args.display if args.display is not None and 0 <= args.display < len(sizes) else 0
    pg.display.gl_set_attribute(pg.GL_CONTEXT_MAJOR_VERSION,3)
    pg.display.gl_set_attribute(pg.GL_CONTEXT_MINOR_VERSION,3)
    pg.display.gl_set_attribute(pg.GL_CONTEXT_PROFILE_MASK,pg.GL_CONTEXT_PROFILE_CORE)
    pg.display.gl_set_attribute(pg.GL_MULTISAMPLEBUFFERS,0)
    pg.display.gl_set_attribute(pg.GL_MULTISAMPLESAMPLES,0)
    pg.display.set_caption(f"Wavefield {wf.VERSION} — Tab Settings")
    wf.set_window_icon()
    dw,dh = sizes[primary]
    pg.display.set_mode((min(1280,dw),min(720,dh)),pg.OPENGL|pg.DOUBLEBUF|pg.RESIZABLE,display=primary)
    from pygame._sdl2.video import Window
    window = Window.from_display_module()
    wf.set_fullscreen(window,False)
    display = DisplayController(wf,window)
    ctx = wf.gl.create_context(require=330)
    audio = AudioInput(wf)
    paused = False
    save_error = ""
    try:
        renderer = wf.Renderer(ctx,cfg.render_height)
        apply_effects(renderer,cfg)
        audio.configure(cfg, temporary_demo=temporary_demo)
        clock = pg.time.Clock()
        start = last = time.monotonic()
        elapsed = previous = 0.0
        last_publish = -10.0
        last_saved = 0.0
        dirty = False
        frame_pending = True
        settings_ack = 0
        palette_ack = 0
        palette_message = ""
        palette_error = False
        frozen_frame = None  # (time, detached Features), last successfully rendered
        running = True
        if args.fullscreen:
            display.request_fullscreen(cfg.display_index(sizes),start)

        def publish(raise_window=False):
            ds = pg.display.get_desktop_sizes()
            bridge.send({"type":"state","settings":asdict(cfg),"displays":[list(x) for x in ds],
                "effects":renderer.effective_effects(),"settings_ack":settings_ack,
                "palette_ack":palette_ack,"palette_message":palette_message,"palette_error":palette_error,
                "frame_pending":frame_pending,"spin_active":renderer.orientation.spin_started is not None,
                "spin_wait":round(renderer.orientation.spin_wait(),1),
                "actual_display":window.display_index,"fullscreen":display.fullscreen,
                "moving":display.pending is not None,"paused":paused,"audio_status":audio.status,
                "audio_permission_required":audio.permission_required,
                "audio_permission_demo":audio.permission_demo,
                "audio_permission_command":audio_connect_command() if audio.permission_required else "",
                "display_status":display.status,"save_status":save_error,"fps":round(clock.get_fps(),1),
                "render_size":list(renderer.size),"rms":round(audio.analyzer.rms,4),
                "spin_count":renderer.orientation.spin_count,"version":wf.VERSION,
                "raise_window":raise_window})
        def open_settings():
            nonlocal settings_ack,palette_ack,palette_message,palette_error
            try:
                already_open = bridge.open()
                if not already_open:
                    settings_ack = palette_ack = 0
                    palette_message = ""
                    palette_error = False
                publish(raise_window=already_open)
            except OSError as exc:
                print(f"Settings unavailable: {exc}",file=sys.stderr,flush=True)
        def change_settings(patch):
            nonlocal dirty, frame_pending
            old_audio = (cfg.audio_mode,cfg.source)
            old_effects = tuple(getattr(cfg,key) for key in EFFECTS)
            if cfg.update(patch):
                apply_effects(renderer,cfg)
                if old_effects != tuple(getattr(cfg,key) for key in EFFECTS):
                    print("Effects: " + ", ".join(f"{key}={'on' if value else 'off'}"
                          for key,value in renderer.effective_effects().items()),flush=True)
                if (cfg.audio_mode,cfg.source) != old_audio:
                    audio.configure(cfg, demo_on_denial=audio.permission_demo)
                dirty = True
                frame_pending = True
            elif isinstance(patch,dict) and audio.permission_demo and patch.get("audio_mode") == cfg.audio_mode:
                # Selecting the already-preferred live input also retries
                # after a temporary demo; no settings change is needed.
                audio.configure(cfg, demo_on_denial=True)
        def target():
            return cfg.display_index(pg.display.get_desktop_sizes())

        open_settings()
        print("Tab/F2 settings | F11 fullscreen | Space pause | C geometry | Q/Esc quit",flush=True)
        keys = {pg.K_g:"grid",pg.K_e:"electric",pg.K_p:"motes",pg.K_r:"pulses",pg.K_t:"twist"}
        while running:
            now = time.monotonic()
            dt = min(.1,max(.001,now-last))
            for e in pg.event.get():
                if e.type == pg.QUIT:
                    running = False
                elif e.type == pg.KEYDOWN:
                    if e.key in (pg.K_ESCAPE,pg.K_q):
                        running = False
                    elif e.key in (pg.K_TAB,pg.K_F2):
                        open_settings()
                    elif e.key == pg.K_F11:
                        if display.fullscreen or display.pending is not None:
                            display.request_windowed()
                        else:
                            display.request_fullscreen(target(),now)
                    elif e.key == pg.K_SPACE:
                        paused = not paused
                    elif e.key == pg.K_c:
                        change_settings({"geometry":GEOMETRIES[(GEOMETRIES.index(cfg.geometry)+1)%len(GEOMETRIES)]})
                    elif e.key in keys:
                        key = keys[e.key]
                        change_settings({key:not getattr(cfg,key)})
                    elif e.key == pg.K_s and cfg.twist:
                        renderer.orientation.request_spin()
                    elif e.key == pg.K_UP:
                        change_settings({"gain":min(2.5,cfg.gain+.15)})
                    elif e.key == pg.K_DOWN:
                        change_settings({"gain":max(.15,cfg.gain-.15)})
                    elif e.key == pg.K_F1:
                        print(f"FPS {clock.get_fps():.1f}; render {renderer.size}; audio {audio.analyzer.rms:.4f}; spins {renderer.orientation.spin_count}",flush=True)
            for cmd in bridge.messages():
                action = cmd.get("action")
                if action == "set":
                    change_settings(cmd.get("settings",{}))
                    request_id = cmd.get("request_id")
                    if type(request_id) is int and request_id > settings_ack:
                        settings_ack = request_id
                elif action in ("palette_load","palette_save","palette_rename","palette_delete","palette_import"):
                    # Commit the complete catalog and active colors atomically.
                    # A failed write must not claim a named palette was saved.
                    request_id=cmd.get("request_id")
                    candidate=deepcopy(cfg)
                    try:
                        if action=="palette_import":
                            message=candidate.import_palettes(cmd.get("document"))
                        else:
                            message=candidate.palette_action(action,cmd.get("name"),
                                                            cmd.get("new_name"),cmd.get("overwrite",False))
                        store.save(candidate)
                    except (ValueError,OSError) as exc:
                        palette_message=str(exc)
                        palette_error=True
                    else:
                        changed=candidate.palette!=cfg.palette
                        cfg=candidate
                        if changed:
                            apply_effects(renderer,cfg)
                            frame_pending=True
                        dirty=False
                        last_saved=now
                        save_error=""
                        palette_message=message
                        palette_error=False
                    if type(request_id) is int and request_id > settings_ack:
                        settings_ack=request_id
                    palette_ack=settings_ack
                elif action == "fullscreen":
                    display.request_fullscreen(target(),now)
                elif action == "windowed":
                    display.request_windowed()
                elif action == "pause":
                    paused = not paused
                elif action == "spin" and cfg.twist:
                    renderer.orientation.request_spin()
                elif action == "retry_audio":
                    audio.configure(cfg, demo_on_denial=audio.permission_demo)
                elif action == "reset":
                    defaults=asdict(Settings())
                    defaults.pop("custom_palettes")  # saved palettes are never reset
                    change_settings(defaults)
                elif action == "quit":
                    running = False
                publish()
            if not running:
                break
            display.tick(now)
            previous = elapsed
            if not paused:
                elapsed += max(0.,now-last)
            f = audio.features(elapsed,previous,dt,now-start)
            was_pending = frame_pending
            if paused:
                # Redraw on a control change using the last visible frame's
                # exact time and detached audio data, not the live microphone
                # or music. The animation and historical terrain stay frozen.
                if frame_pending or frozen_frame is None:
                    if frozen_frame is None:
                        frozen_frame = (elapsed,deepcopy(f))
                    stamp, frozen = frozen_frame
                    if wf.present_frame(renderer,ctx,stamp,0.0,frozen):
                        frame_pending = False
                else:
                    present_paused(wf,renderer,ctx)
            else:
                if wf.present_frame(renderer,ctx,elapsed,dt,f):
                    frozen_frame = (elapsed,deepcopy(f))
                    frame_pending = False
            if was_pending and not frame_pending:
                publish()
            if dirty and now-last_saved >= .25:
                try:
                    store.save(cfg)
                    save_error = ""
                except OSError as exc:
                    save_error = f"Could not save settings: {exc}"
                dirty = False
                last_saved = now
            if now-last_publish >= .5:
                publish()
                last_publish = now
            last = now
            clock.tick(cfg.fps)
        if dirty:
            try:
                store.save(cfg)
            except OSError as exc:
                print(f"Could not save settings: {exc}",file=sys.stderr)
    finally:
        bridge.close()
        audio.close()
        ctx.release()
        pg.quit()
