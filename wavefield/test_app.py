"""Desktop app tests: storage, runtime controls, display selection and source list."""
import argparse
import json
from dataclasses import asdict
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
import numpy as np

import wavefield as wf
from app_config import Settings, SettingsStore, EFFECTS, GEOMETRIES
from app_identity import APP_WM_CLASS, ICON_SIZES, icon_path
from app_runtime import AudioInput, DisplayController, apply_effects, run_desktop
from audio_permissions import AudioPermission
from settings_ui import list_audio_sources, SettingsWindow
from palettes import (DEFAULT_PALETTE, PALETTE_PRESETS, BAND_KEYS, rgb, shade_tones, WAVE_TONES, GRID_TONES,
                      palette_document, parse_palette_document, read_palette_file, write_palette_file,
                      MAX_CUSTOM_PALETTES, MAX_PALETTE_FILE_BYTES)

class DesktopIdentityTests(unittest.TestCase):
    def test_source_icons_are_complete_and_have_transparency(self):
        import struct
        for size in ICON_SIZES:
            path=icon_path(size)
            self.assertIsNotNone(path,size)
            data=path.read_bytes()
            self.assertEqual(data[:8],b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II",data[16:24]),(size,size))
            self.assertEqual(data[25],6)   # PNG RGBA, including transparent corners
        with self.assertRaises(ValueError):
            icon_path(9)

    def test_icon_lookup_supports_installed_prefix_and_missing_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            module=root/"usr/lib/wavefield/app_identity.py"
            path=root/"usr/share/icons/hicolor/128x128/apps/wavefield.png"
            path.parent.mkdir(parents=True)
            path.touch()
            with patch("app_identity.__file__",str(module)):
                self.assertEqual(icon_path(128),path)
                self.assertIsNone(icon_path(32))

    def test_launcher_matches_application_identity(self):
        text=(Path(__file__).resolve().parent.parent/"packaging/wavefield.desktop").read_text()
        self.assertIn(f"StartupWMClass={APP_WM_CLASS}\n",text)
        self.assertIn("Icon=wavefield\n",text)
        self.assertIn("Exec=/usr/bin/wavefield --desktop-launch\n",text)
        self.assertIn("TryExec=/usr/bin/wavefield\n",text)
        self.assertIn("Terminal=false\n",text)
        self.assertEqual(os.environ["SDL_VIDEO_X11_WMCLASS"],APP_WM_CLASS)

    def test_window_icon_failure_is_nonfatal(self):
        with patch.object(wf.pygame.display,"set_icon") as set_icon:
            wf.set_window_icon()
            self.assertEqual(set_icon.call_count,1)
            set_icon.side_effect=wf.pygame.error("unavailable")
            wf.set_window_icon()  # app still opens on backends without window icons


class SettingsTests(unittest.TestCase):
    def test_defaults_validation_and_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=SettingsStore(Path(tmp)/"config"/"settings.json")
            cfg=store.load()
            self.assertEqual(cfg.fps,30)
            cfg.update({"audio_mode":"demo","gain":1.75,"target_display":1,"pulses":False,
                        "fps":60,"render_height":720,"grid":False})
            store.save(cfg)
            self.assertEqual(store.load(),cfg)
            self.assertFalse(cfg.update({"fps":999,"gain":float("nan"),"render_height":1,
                                         "audio_mode":"unexpected","grid":"false","source":"a\0b"}))
            self.assertEqual(store.load().gain,1.75)
            self.assertEqual(cfg.display_index([(1280,720),(3840,2160)]),1)
            self.assertEqual(cfg.display_index([(1920,1080)]),0)
            store.path.write_text("{bad json")
            self.assertEqual(store.load(),Settings())

    def test_geometry_setting_migrates_and_persists(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=SettingsStore(Path(tmp)/"settings.json")
            store.path.write_text('{"gain":1.4}')
            cfg=store.load()
            self.assertEqual(cfg.geometry,"flat")
            store.path.write_text('{"gain":1.4,"cylinder":true}')
            cfg=store.load()
            self.assertEqual(cfg.geometry,"thistledown")
            self.assertEqual(cfg.gain,1.4)
            store.path.write_text('{"cylinder":false}')
            self.assertEqual(store.load().geometry,"flat")
            for invalid in (True, 2, "tunnel", None):
                self.assertFalse(cfg.update({"geometry":invalid}))
            store.path.write_text('{"geometry":"cylinder"}')
            self.assertEqual(store.load().geometry,"thistledown")
            for geometry in GEOMETRIES:
                cfg.update({"geometry":geometry})
                store.save(cfg)
                self.assertEqual(store.load().geometry,geometry)
            self.assertNotIn("cylinder",json.loads(store.path.read_text()))
            r=Mock()
            apply_effects(r,cfg)
            self.assertEqual(r.geometry,"event-horizon")

    def test_rotation_settings_migrate_validate_and_persist(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=SettingsStore(Path(tmp)/"settings.json")
            store.path.write_text('{"gain":1.4,"twist":true}')
            cfg=store.load()
            self.assertEqual((cfg.spin_rest,cfg.spin_speed),(10,1.))
            for patch in ({"spin_rest":-1},{"spin_rest":61},{"spin_rest":2.5},
                          {"spin_rest":True},{"spin_speed":True},{"spin_speed":.49},
                          {"spin_speed":2.01},{"spin_speed":float("nan")}):
                self.assertFalse(cfg.update(patch),patch)
            self.assertTrue(cfg.update({"spin_rest":0,"spin_speed":1.75}))
            store.save(cfg)
            cfg=store.load()
            self.assertEqual((cfg.spin_rest,cfg.spin_speed),(0,1.75))
            self.assertEqual(cfg.gain,1.4)
            self.assertTrue(cfg.update({"spin_rest":60,"spin_speed":.5}))
            r=Mock()
            apply_effects(r,cfg)
            r.orientation.configure_spin.assert_called_once_with(60,.5)

    def test_palette_partial_save_migration_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=SettingsStore(Path(tmp)/"settings.json")
            store.path.write_text('{"gain":1.4,"fps":45}')
            cfg=store.load()
            self.assertEqual(cfg.palette,DEFAULT_PALETTE)
            self.assertTrue(cfg.update({"palette":{"bass":"#aa01fF","wave":"#123456",
                                                   "grid":"INVALID","noise":"#000000"}}))
            self.assertEqual(cfg.palette["bass"],"#AA01FF")
            self.assertEqual(cfg.palette["wave"],"#123456")
            self.assertEqual(cfg.palette["grid"],DEFAULT_PALETTE["grid"])
            self.assertFalse(cfg.update({"palette":{"bass":"#123","wave":123}}))
            self.assertFalse(cfg.update({"palette":None}))
            self.assertEqual(Settings().palette,DEFAULT_PALETTE)
            store.save(cfg)
            self.assertEqual(store.load(),cfg)
            self.assertEqual(store.load().gain,1.4)
            cfg.update({"palette":PALETTE_PRESETS["Original"]})
            self.assertEqual(cfg.palette,DEFAULT_PALETTE)

    def test_named_palette_lifecycle_and_reset_keeps_collection(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=SettingsStore(Path(tmp)/"settings.json")
            cfg=store.load()
            cfg.update({"palette":{"wave":"#AA2244","bass":"#0011FF"}})
            saved=cfg.palette.copy()
            cfg.palette_action("palette_save","  My Sunset  ")
            self.assertEqual(cfg.palette_name,"My Sunset")
            self.assertEqual(cfg.custom_palettes,{"My Sunset":saved})
            cfg.update({"palette":{"wave":"#EEAABB"}})
            self.assertNotEqual(cfg.palette,cfg.custom_palettes["My Sunset"])
            with self.assertRaises(ValueError):
                cfg.palette_action("palette_save","my sunset")
            for reserved in ("original","AURORA","Current colors (unnamed)","Custom","\n","a\0b"):
                with self.assertRaises(ValueError):
                    cfg.palette_action("palette_save",reserved,overwrite=True)
            cfg.palette_action("palette_load","MY SUNSET")
            self.assertEqual(cfg.palette,saved)
            cfg.palette_action("palette_rename","My Sunset","Nightfall")
            self.assertEqual(cfg.palette_name,"Nightfall")
            cfg.update({"palette":{"wave":"#112233"}})
            modified=cfg.palette.copy()
            cfg.palette_action("palette_save","nightfall",overwrite=True)
            self.assertEqual(cfg.custom_palettes["Nightfall"],modified)
            # Duplicate contents are allowed but retain the named identity.
            cfg.palette_action("palette_save","Second")
            with self.assertRaises(ValueError):
                cfg.palette_action("palette_rename","Nightfall","SECOND")
            store.save(cfg)
            cfg=store.load()
            self.assertEqual(cfg.palette_name,"Second")
            self.assertEqual(cfg.custom_palettes["Nightfall"],modified)
            self.assertEqual(cfg.custom_palettes["Second"],modified)
            cfg.palette_action("palette_delete","Second")
            self.assertEqual(cfg.palette_name,"")
            self.assertEqual(cfg.palette,modified)
            self.assertEqual(cfg.custom_palettes,{"Nightfall":modified})
            # Generic reset does not accept a replacement catalog.
            cfg.update(asdict(Settings()))
            self.assertEqual(cfg.palette_name,"Original")
            self.assertEqual(cfg.palette,DEFAULT_PALETTE)
            self.assertEqual(cfg.custom_palettes,{"Nightfall":modified})
            store.save(cfg)
            self.assertEqual(store.load(),cfg)

    def test_named_palette_migration_and_malformed_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=SettingsStore(Path(tmp)/"settings.json")
            old={**DEFAULT_PALETTE,"wave":"#ff7744"}
            store.path.write_text(json.dumps({"palette":old,"spin_speed":1.75}))
            cfg=store.load()
            self.assertEqual(cfg.palette_name,"")
            self.assertEqual(cfg.palette["wave"],"#FF7744")
            self.assertEqual(cfg.spin_speed,1.75)
            self.assertEqual(cfg.custom_palettes,{})
            cfg.palette_action("palette_save","Migrated")
            valid=cfg.palette.copy()
            store.path.write_text(json.dumps({"palette":valid,"palette_name":"Good",
                    "custom_palettes":{"Good":valid,"GOOD":DEFAULT_PALETTE,
                                       "Original":valid,"Bad":{"wave":"#222222"},
                                       "Broken":{**valid,"bass":"#nothex"}}}))
            cfg=store.load()
            self.assertEqual(cfg.custom_palettes,{"Good":valid})
            self.assertEqual(cfg.palette_name,"Good")
            self.assertEqual(cfg.palette,valid)
            # Built-in matching works for old versions without a name field.
            store.path.write_text(json.dumps({"palette":PALETTE_PRESETS["Ember"]}))
            self.assertEqual(store.load().palette_name,"Ember")

    def test_portable_palette_roundtrip_single_and_collection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"share.json"
            saved={"Orange skies":{**DEFAULT_PALETTE,"wave":"#ffa044"},
                   "夜空":PALETTE_PRESETS["Ice"]}
            write_palette_file(path,saved)
            doc=read_palette_file(path)
            self.assertEqual(set(doc),{"format","version","palettes"})
            self.assertEqual(parse_palette_document(doc),{
                "Orange skies":{**DEFAULT_PALETTE,"wave":"#FFA044"},
                "夜空":PALETTE_PRESETS["Ice"]})
            cfg=Settings(spin_speed=1.6,grid=False)
            original=cfg.palette.copy()
            cfg.import_palettes(doc)
            self.assertEqual(cfg.palette,original)
            self.assertEqual(cfg.spin_speed,1.6)
            self.assertFalse(cfg.grid)
            one=palette_document({"Orange skies":saved["Orange skies"]})
            cfg.import_palettes(one)
            self.assertEqual(cfg.palette_name,"Orange skies")
            self.assertEqual(cfg.palette["wave"],"#FFA044")

    def test_portable_palette_conflicts_reuse_exact_matches_and_protect_builtins(self):
        cfg=Settings()
        cfg.custom_palettes={"Sunset":DEFAULT_PALETTE.copy()}
        incoming=palette_document({"sunset":PALETTE_PRESETS["Ember"],
                                   "Original":PALETTE_PRESETS["Original"]})
        cfg.import_palettes(incoming)
        self.assertEqual(cfg.custom_palettes["Sunset"],DEFAULT_PALETTE)
        self.assertEqual(cfg.custom_palettes["sunset (2)"],PALETTE_PRESETS["Ember"])
        self.assertEqual(cfg.custom_palettes["Original (imported)"],DEFAULT_PALETTE)
        before=cfg.custom_palettes.copy()
        cfg.import_palettes(incoming)
        self.assertEqual(cfg.custom_palettes,before)
        cfg.import_palettes(palette_document({"SUNSET":PALETTE_PRESETS["Ember"]}))
        self.assertEqual(cfg.palette_name,"sunset (2)")
        self.assertEqual(cfg.palette,PALETTE_PRESETS["Ember"])

    def test_import_is_all_or_nothing_and_rejects_bad_files(self):
        cfg=Settings()
        cfg.custom_palettes={f"Palette {i}":DEFAULT_PALETTE.copy() for i in range(MAX_CUSTOM_PALETTES-1)}
        before=cfg.custom_palettes.copy()
        with self.assertRaisesRegex(ValueError,"limit"):
            cfg.import_palettes(palette_document({"New 1":DEFAULT_PALETTE,"New 2":DEFAULT_PALETTE}))
        self.assertEqual(cfg.custom_palettes,before)
        valid=palette_document({"New":DEFAULT_PALETTE})
        malformed=[None,{}, {**valid,"version":True},{**valid,"version":2},
                   {**valid,"palettes":[]},
                   {**valid,"palettes":[{"name":"New","colors":{"wave":"#000000"}}]},
                   {**valid,"palettes":[*valid["palettes"],*valid["palettes"]]},
                   {**valid,"palettes":[{"name":"New","colors":{**DEFAULT_PALETTE,"wave":"bad"}}]}]
        for doc in malformed:
            with self.assertRaises(ValueError): cfg.import_palettes(doc)
            self.assertEqual(cfg.custom_palettes,before)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"file.json"
            for contents in (b"broken",b"\xff",b"{}",b" "*(MAX_PALETTE_FILE_BYTES+1),
                             b'{"version":1,"version":2}'):
                p.write_bytes(contents)
                with self.assertRaises(ValueError): read_palette_file(p)

    def test_live_palette_writes_all_shaders_without_recreating_geometry(self):
        ctx=wf.gl.create_standalone_context(require=330,backend="egl")
        try:
            r=wf.Renderer(ctx,540,twist_enabled=False)
            programs=(r.grid_program,r.impact_program,r.particle_program)
            def expected(p):
                return np.array([rgb(p[k]) for k in BAND_KEYS])
            for p in programs:
                np.testing.assert_allclose(p["spectrum_palette"].value,expected(DEFAULT_PALETTE),atol=1e-6)
            np.testing.assert_allclose(r.wave_program["wave_tones"].value,WAVE_TONES[:5],atol=1e-6)
            np.testing.assert_allclose(r.grid_program["grid_tones"].value,GRID_TONES,atol=1e-6)
            history=r.history
            vao=r.wave_vao
            palette=PALETTE_PRESETS["Ember"]
            r.set_palette(palette)
            for p in programs:
                np.testing.assert_allclose(p["spectrum_palette"].value,expected(palette),atol=1e-6)
            self.assertIs(r.history,history)
            self.assertIs(r.wave_vao,vao)
            self.assertGreater(r.wave_program["wave_tones"].value[1][0],r.wave_program["wave_tones"].value[1][2])
            r.set_palette(DEFAULT_PALETTE)
            np.testing.assert_allclose(r.grid_program["seam_tones"].value,WAVE_TONES[5:],atol=1e-6)
            self.assertEqual(ctx.error,"GL_NO_ERROR")
        finally:
            ctx.release()

    def test_live_effect_application(self):
        r=Mock()
        cfg=Settings(grid=False,impacts=False,afterglow=False,twist=False,gain=1.65,
                     render_height=540)
        apply_effects(r,cfg)
        self.assertFalse(r.grid_enabled)
        self.assertFalse(r.impacts_enabled)
        self.assertFalse(r.afterglow_enabled)
        self.assertFalse(r.twist_enabled)
        self.assertTrue(r.particles_enabled)
        self.assertEqual(r.gain,1.65)
        self.assertEqual(r.max_height,540)
        r.set_palette.assert_called_once_with(DEFAULT_PALETTE)

class PaletteControlTests(unittest.TestCase):
    def palette_ui(self):
        ui=SettingsWindow.__new__(SettingsWindow)
        ui.root=Mock()
        ui.effect_request_id=0
        ui.palette_pending=None
        ui.palette_notice=""
        ui.palette_notice_error=False
        ui.palette_name="Original"
        ui.palette=DEFAULT_PALETTE.copy()
        ui.custom_palettes={}
        ui.swatches={}
        ui.preview=Mock()
        ui.preview.winfo_width.return_value=400
        ui.preset_var=Mock()
        ui.preset_combo=Mock()
        ui.palette_buttons={k:Mock() for k in ("save","update","rename","delete","import","export","export_all")}
        ui.palette_status=Mock()
        ui.send=Mock()
        ui.state={"settings":asdict(Settings()),"settings_ack":0}
        return ui

    def test_palette_ack_preserves_optimistic_colors_and_manages_buttons(self):
        ui=self.palette_ui()
        ui.refresh_palette_controls()
        self.assertEqual(ui.palette_buttons["delete"].configure.call_args.kwargs["state"],"disabled")
        ui.apply_palette({"wave":"#FF6688"})
        self.assertEqual(ui.palette["wave"],"#FF6688")
        ui.send.assert_called_with("set",settings={"palette":{"wave":"#FF6688"}},request_id=1)
        # Old snapshots can't revert an unsaved swatch.
        ui.refresh_palette_controls()
        self.assertEqual(ui.palette["wave"],"#FF6688")
        ui.request_palette("palette_save","My palette")
        ui.send.assert_called_with("palette_save",name="My palette",request_id=2)
        self.assertEqual(ui.palette_buttons["save"].configure.call_args.kwargs["state"],"disabled")
        saved=ui.palette.copy()
        ui.state.update(settings={**asdict(Settings()),"palette_name":"My palette",
                                  "palette":saved,"custom_palettes":{"My palette":saved}},
                        settings_ack=2,palette_ack=2,palette_message="Saved My palette.",palette_error=False)
        ui.refresh_palette_controls()
        self.assertEqual(ui.palette_name,"My palette")
        self.assertEqual(ui.palette_buttons["rename"].configure.call_args.kwargs["state"],"normal")
        self.assertEqual(ui.palette_buttons["update"].configure.call_args.kwargs["state"],"disabled")
        ui.apply_palette({"bass":"#005511"})
        self.assertEqual(ui.palette_buttons["update"].configure.call_args.kwargs["state"],"normal")
        self.assertEqual(ui.custom_palettes["My palette"],saved)

    def test_export_current_and_import_file_callbacks(self):
        ui=self.palette_ui()
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"test-palette.json"
            ui.palette={**DEFAULT_PALETTE,"wave":"#ABC123"}
            ui.palette_name="Custom test"
            # Current edits may precede the renderer acknowledgement.
            ui.palette_pending=(3,time.monotonic(),False)
            ui.effect_request_id=3
            with patch("settings_ui.filedialog.asksaveasfilename",return_value=str(path)):
                ui.export_current_palette()
            self.assertEqual(parse_palette_document(read_palette_file(path)),
                             {"Custom test":ui.palette})
            ui.palette_pending=None
            with patch("settings_ui.filedialog.askopenfilename",return_value=str(path)):
                ui.import_palette_file()
            ui.send.assert_called_with("palette_import",name=None,request_id=4,document=read_palette_file(path))
            self.assertTrue(ui.palette_pending[2])

class RotationControlTests(unittest.TestCase):
    def test_pending_rotation_edits_wait_for_ack_and_reset_independently(self):
        ui=SettingsWindow.__new__(SettingsWindow)
        ui.root=Mock()
        ui.updating=False
        ui.effect_request_id=3
        ui.rotation_vars={key:Mock() for key in ("spin_rest","spin_speed")}
        ui.rotation_labels={key:Mock() for key in ui.rotation_vars}
        ui.rotation_scales={key:Mock() for key in ui.rotation_vars}
        ui.rotation_after={}
        ui.rotation_pending={}
        ui.rotation_status=Mock()
        ui.rotation_test=Mock()
        ui.send=Mock()
        ui.state={"settings":asdict(Settings()),"settings_ack":3,"spin_wait":0}
        ui.rotation_vars["spin_speed"].get.return_value=1.76
        ui.on_rotation_change("spin_speed",1.76)
        ui.refresh_rotation_controls()
        ui.rotation_vars["spin_speed"].set.assert_not_called()
        # Fire the actual debounced request.
        ui.root.after.call_args.args[1]()
        ui.send.assert_called_with("set",settings={"spin_speed":1.75},request_id=4)
        ui.refresh_rotation_controls()
        ui.rotation_vars["spin_speed"].set.assert_not_called()
        ui.state["settings_ack"]=4
        ui.state["settings"]["spin_speed"]=1.75
        ui.refresh_rotation_controls()
        ui.rotation_vars["spin_speed"].set.assert_called_once_with(1.75)
        self.assertEqual(ui.rotation_pending,{})
        ui.reset_rotation()
        ui.send.assert_called_with("set",settings={"spin_rest":10,"spin_speed":1.},request_id=5)
        self.assertEqual(set(ui.rotation_pending),{"spin_rest","spin_speed"})

class GeometryControlTests(unittest.TestCase):
    def test_geometry_selection_survives_stale_acknowledgements(self):
        ui=object.__new__(SettingsWindow)
        ui.state={"settings":asdict(Settings()),"settings_ack":0}
        ui.geometry_var=Mock()
        ui.geometry_combo=Mock()
        ui.geometry_status=Mock()
        ui.geometry_pending=None
        ui.effect_request_id=0
        ui.updating=False
        ui.send=Mock()
        ui.geometry_var.get.return_value="Thistledown"
        ui.on_geometry()
        ui.send.assert_called_with("set",settings={"geometry":"thistledown"},request_id=1)
        ui.geometry_var.get.return_value="Vortex"
        ui.on_geometry()
        ui.send.assert_called_with("set",settings={"geometry":"vortex"},request_id=2)
        ui.state={"settings":asdict(Settings(geometry="thistledown")),"settings_ack":1}
        ui.refresh_geometry_controls()
        ui.geometry_var.set.assert_called_with("Vortex")
        self.assertEqual(ui.geometry_pending[0],2)
        ui.state={"settings":asdict(Settings(geometry="vortex")),"settings_ack":2}
        ui.refresh_geometry_controls()
        self.assertIsNone(ui.geometry_pending)
        ui.geometry_var.set.assert_called_with("Vortex")


class EffectControlTests(unittest.TestCase):
    def test_fast_clicks_are_not_overwritten_by_old_snapshots(self):
        ui=SettingsWindow.__new__(SettingsWindow)
        ui.updating=False
        ui.effect_request_id=0
        ui.effect_pending={}
        ui.effect_buttons={key:Mock() for key in EFFECTS}
        ui.effect_notes={key:Mock() for key in EFFECTS}
        ui.effects_status=Mock()
        ui.send=Mock()
        ui.state={"settings":asdict(Settings()),"effects":{key:True for key in EFFECTS},
                  "settings_ack":0,"frame_pending":False}
        ui.toggle_effect("grid")
        ui.send.assert_called_with("set",settings={"grid":False},request_id=1)
        ui.refresh_effect_controls()  # stale heartbeat should not undo the click
        self.assertEqual(ui.effect_buttons["grid"].configure.call_args.kwargs["text"],"OFF…")
        ui.toggle_effect("grid")
        ui.send.assert_called_with("set",settings={"grid":True},request_id=2)
        ui.state["settings_ack"]=1
        ui.state["settings"]["grid"]=False
        ui.state["effects"]["grid"]=False
        ui.refresh_effect_controls()
        self.assertEqual(ui.effect_buttons["grid"].configure.call_args.kwargs["text"],"ON…")
        ui.state["settings_ack"]=2
        ui.state["settings"]["grid"]=True
        ui.state["effects"]["grid"]=True
        ui.refresh_effect_controls()
        self.assertEqual(ui.effect_pending,{})
        self.assertEqual(ui.effect_buttons["grid"].configure.call_args.kwargs["text"],"ON")
        ui.state["settings"]["pulses"]=False
        for key in ("pulses","impacts","afterglow","motes"):
            ui.state["effects"][key]=False
        ui.refresh_effect_controls()
        self.assertEqual(ui.effect_notes["motes"].configure.call_args.kwargs["text"],"Requires spectrum sparks")

    def test_impact_visibility_does_not_disable_collision_afterglow_or_motes(self):
        from test_wavefield import SpectrumPulseTests
        ctx=wf.gl.create_standalone_context(require=330,backend="egl")
        try:
            r=wf.Renderer(ctx,540,twist_enabled=False)
            cfg=Settings(impacts=False,twist=False)
            apply_effects(r,cfg)
            r.advance_history(0,SpectrumPulseTests.features(10))
            r.advance_history(wf.IMPACT_TRAVEL_TIME,SpectrumPulseTests.features())
            self.assertEqual(len(r.afterglow.events),1)
            self.assertEqual(np.count_nonzero(r.particles.life>0),1)
            self.assertFalse(r.effective_effects()["impacts"])
            self.assertTrue(r.effective_effects()["afterglow"])
            self.assertTrue(r.effective_effects()["motes"])
            size=(960,540)
            target=ctx.simple_framebuffer(size)
            f=SpectrumPulseTests.features()
            t=wf.IMPACT_TRAVEL_TIME+.6
            def frame():
                r.render(size,t,0,f,target)
                return np.frombuffer(target.read(components=3,alignment=1),np.uint8).astype(int)
            all_visible=frame()
            cfg.update({"motes":False})
            apply_effects(r,cfg)
            without_motes=frame()
            self.assertGreater(np.maximum(all_visible-without_motes,0).max(),30)
            cfg.update({"afterglow":False})
            apply_effects(r,cfg)
            without_both=frame()
            self.assertGreater(np.maximum(without_motes-without_both,0).max(),10)
            cfg.update({"motes":True,"afterglow":True,"pulses":False})
            apply_effects(r,cfg)
            np.testing.assert_array_equal(frame(),without_both)
            for key in ("pulses","impacts","afterglow","motes"):
                self.assertFalse(r.effective_effects()[key],key)
            self.assertEqual(ctx.error,"GL_NO_ERROR")
        finally:
            ctx.release()

class DisplayTests(unittest.TestCase):
    def test_move_waits_for_target_and_preserves_original_window(self):
        fake=Mock()
        fake.pygame.display.get_desktop_sizes.return_value=[(1920,1080),(3840,2160)]
        window=Mock()
        window.display_index=0
        window.position=(200,100)
        window.size=(1280,720)
        ctl=DisplayController(fake,window)
        ctl.request_fullscreen(1,0.0)
        self.assertEqual(window.position,(0x2FFF0001,0x2FFF0001))
        fake.set_fullscreen.assert_not_called()
        ctl.tick(.2)
        fake.set_fullscreen.assert_not_called()
        window.display_index=1
        ctl.tick(.3)
        fake.set_fullscreen.assert_called_once_with(window,True)
        self.assertTrue(ctl.fullscreen)
        ctl.request_windowed()
        self.assertFalse(ctl.fullscreen)
        self.assertEqual(window.position,(200,100))
        self.assertEqual(window.size,(1280,720))
        fake.set_fullscreen.assert_called_with(window,False)
        fake.pygame.display.set_mode.assert_not_called()

    def test_failed_move_reports_and_does_not_fullscreen_wrong_monitor(self):
        fake=Mock()
        fake.pygame.display.get_desktop_sizes.return_value=[(1920,1080),(3840,2160)]
        window=Mock(display_index=0,position=(0,0),size=(1280,720))
        ctl=DisplayController(fake,window)
        ctl.request_fullscreen(1,0)
        ctl.tick(1.0)
        self.assertFalse(ctl.fullscreen)
        self.assertIsNone(ctl.pending)
        self.assertIn("Drag",ctl.status)
        fake.set_fullscreen.assert_not_called()

class InputTests(unittest.TestCase):
    def test_system_source_switch_and_disconnect_are_recoverable(self):
        fake=Mock()
        fake.AudioAnalyzer.side_effect=wf.AudioAnalyzer
        fake.Features=wf.Features
        fake.demo_features=wf.demo_features
        first,second=Mock(error=None),Mock(error=None)
        fake.AudioCapture.side_effect=[first,second]
        audio=AudioInput(fake)
        with patch("app_runtime.subprocess.run") as call:
            call.return_value.stdout="alsa_output.test\n"
            audio.configure(Settings())
        fake.AudioCapture.assert_called_with("alsa_output.test.monitor")
        audio.configure(Settings(audio_mode="source",source="test.input"))
        first.close.assert_called_once()
        fake.AudioCapture.assert_called_with("test.input")
        second.error="Device disconnected"
        f=audio.features(1.,.9,1/30,1.)
        self.assertEqual(f.rms,0.0)
        self.assertIn("disconnected",audio.status.lower())
        second.close.assert_called_once()
        audio.configure(Settings(audio_mode="demo"))
        self.assertIsNone(audio.capture)
        self.assertIn("demo",audio.status)

    def test_snap_denial_does_not_start_capture_and_retry_works(self):
        fake=Mock()
        fake.AudioAnalyzer.side_effect=wf.AudioAnalyzer
        fake.Features=wf.Features
        fake.demo_features=wf.demo_features
        fake.AudioCapture.return_value=Mock(error=None)
        audio=AudioInput(fake)
        cfg=Settings(audio_mode="source",source="test.monitor")
        with patch("app_runtime.snap_audio_permission",return_value=AudioPermission.DISCONNECTED):
            audio.configure(cfg)
            self.assertTrue(audio.permission_required)
            self.assertFalse(audio.permission_demo)
            self.assertIsNone(audio.capture)
            self.assertIn("permission",audio.status.lower())
            fake.AudioCapture.assert_not_called()
            # An explicit temporary demo preserves saved source and never
            # calls the live backend; a denied retry keeps playing the demo.
            audio.configure(cfg,temporary_demo=True)
            self.assertTrue(audio.permission_demo)
            self.assertEqual(audio.mode,"demo")
            self.assertEqual(cfg.audio_mode,"source")
            self.assertEqual(cfg.source,"test.monitor")
            audio.features(1.,.9,1/30,1.)
            audio.configure(cfg,demo_on_denial=True)
            self.assertTrue(audio.permission_demo)
            fake.AudioCapture.assert_not_called()
        with patch("app_runtime.snap_audio_permission",return_value=AudioPermission.CONNECTED):
            audio.configure(cfg,demo_on_denial=True)
            self.assertFalse(audio.permission_required)
            self.assertFalse(audio.permission_demo)
            self.assertEqual(audio.mode,"source")
            fake.AudioCapture.assert_called_once_with("test.monitor")
        with patch("app_runtime.snap_audio_permission",return_value=AudioPermission.DISCONNECTED):
            fake.AudioCapture.return_value.error="Capture ended"
            audio.features(2.,1.9,1/30,2.)
            self.assertTrue(audio.permission_required)
            self.assertIsNone(audio.capture)

    def test_demo_never_checks_or_captures_and_quit_never_opens_display(self):
        fake=Mock()
        fake.AudioAnalyzer.side_effect=wf.AudioAnalyzer
        audio=AudioInput(fake)
        with patch("app_runtime.snap_audio_permission") as check:
            audio.configure(Settings(audio_mode="demo"))
            self.assertFalse(audio.permission_required)
            check.assert_not_called()
            fake.AudioCapture.assert_not_called()
        # Cancel startup before any SDL or GL creation or settings writes.
        store=Mock()
        store.load.return_value=Settings()
        args=argparse.Namespace(geometry=None,demo=False,source=None,display=None,
                                fps=30,render_height=1080,fullscreen=False)
        with patch("app_runtime.startup_audio_choice",return_value="quit"):
            run_desktop(fake,args,store=store,bridge=Mock())
        fake.pygame.display.init.assert_not_called()
        store.save.assert_not_called()

    def test_temporary_demo_honors_no_capture_even_if_permission_changes(self):
        fake=Mock()
        fake.AudioAnalyzer.side_effect=wf.AudioAnalyzer
        audio=AudioInput(fake)
        cfg=Settings()
        with patch("app_runtime.snap_audio_permission",return_value=AudioPermission.CONNECTED) as check:
            audio.configure(cfg,temporary_demo=True)
            self.assertTrue(audio.permission_demo)
            self.assertEqual(audio.mode,"demo")
            self.assertEqual(cfg.audio_mode,"system")
            check.assert_not_called()
            fake.AudioCapture.assert_not_called()

    def test_permission_settings_banner_and_temporary_source(self):
        ui=SettingsWindow.__new__(SettingsWindow)
        ui.sources=[]
        ui.input_combo=Mock()
        ui.input_var=Mock()
        ui.permission_frame=Mock()
        ui.permission_frame.winfo_manager.return_value=""
        ui.permission_command=Mock()
        ui.state={"settings":{"audio_mode":"system"},
                  "audio_permission_required":True,"audio_permission_demo":True,
                  "audio_permission_command":"sudo snap connect wavefield:audio-record"}
        ui.rebuild_sources()
        ui.input_var.set.assert_called_once_with("Temporary demo — audio permission needed")
        self.assertIsNone(ui.audio_choices["Temporary demo — audio permission needed"])
        ui.refresh_permission_controls()
        ui.permission_command.set.assert_called_once_with("sudo snap connect wavefield:audio-record")
        ui.permission_frame.pack.assert_called_once()
        ui.state={"settings":{"audio_mode":"system"}}
        ui.refresh_permission_controls()
        ui.permission_frame.pack_forget.assert_called_once()

    def test_source_enumeration_labels_monitor_vs_input(self):
        with patch("settings_ui.subprocess.run") as call:
            call.return_value.stdout='[{"name":"test.microphone","description":"Microphone","monitor_of_sink":4294967295},{"name":"test.monitor","description":"Speakers","monitor_of_sink":0}]'
            sources,error=list_audio_sources()
        self.assertEqual(error,"")
        self.assertEqual(sources[0]["name"],"test.monitor")
        self.assertTrue(sources[0]["monitor"])
        self.assertFalse(sources[1]["monitor"])

class OffscreenAppTests(unittest.TestCase):
    def test_tab_reopens_and_f2_raises_settings_from_visualizer(self):
        class Bridge:
            def __init__(self): self.opens=0; self.states=[]
            def open(self):
                self.opens+=1
                # Startup, closed/reopened via Tab, already-open via F2.
                return self.opens==3
            def send(self,state): self.states.append(state)
            def messages(self): return ()
            def close(self): pass
        bridge=Bridge()
        old=os.environ.get("SDL_VIDEODRIVER")
        wf.pygame.quit()
        os.environ["SDL_VIDEODRIVER"]=os.environ.get("WAVEFIELD_TEST_SDL_DRIVER", "offscreen")
        events=[[],[wf.pygame.event.Event(wf.pygame.KEYDOWN,key=wf.pygame.K_TAB)],
                [wf.pygame.event.Event(wf.pygame.KEYDOWN,key=wf.pygame.K_F2)],
                [wf.pygame.event.Event(wf.pygame.QUIT)]]
        try:
            with tempfile.TemporaryDirectory() as tmp, patch.object(wf.pygame.event,"get",side_effect=events):
                store=SettingsStore(Path(tmp)/"settings.json")
                args=argparse.Namespace(demo=True,source=None,display=None,fps=30,render_height=540,fullscreen=False)
                run_desktop(wf,args,store=store,bridge=bridge)
                self.assertEqual(bridge.opens,3)
                self.assertTrue(any(state["raise_window"] for state in bridge.states))
        finally:
            wf.pygame.quit()
            if old is None: os.environ.pop("SDL_VIDEODRIVER",None)
            else: os.environ["SDL_VIDEODRIVER"]=old

    def test_palette_import_command_applies_to_live_renderer(self):
        class Bridge:
            def __init__(self): self.stage=0; self.states=[]
            def open(self): return False
            def send(self,state): self.states.append(state)
            def messages(self):
                self.stage+=1
                if self.stage==2:
                    yield {"action":"palette_import","request_id":1,
                           "document":palette_document({"Shared":PALETTE_PRESETS["Aurora"]})}
                if self.stage==4:
                    yield {"action":"quit"}
            def close(self): pass
        bridge=Bridge()
        old=os.environ.get("SDL_VIDEODRIVER")
        wf.pygame.quit()
        os.environ["SDL_VIDEODRIVER"]=os.environ.get("WAVEFIELD_TEST_SDL_DRIVER", "offscreen")
        original=wf.present_frame
        rendered=[]
        def inspect(renderer,ctx,t,dt,f):
            result=original(renderer,ctx,t,dt,f)
            if result:
                rendered.append(renderer.palette.copy())
            return result
        try:
            with tempfile.TemporaryDirectory() as tmp, patch.object(wf,"present_frame",side_effect=inspect):
                store=SettingsStore(Path(tmp)/"settings.json")
                args=argparse.Namespace(demo=True,source=None,display=None,fps=30,render_height=540,fullscreen=False)
                run_desktop(wf,args,store=store,bridge=bridge)
                self.assertEqual(rendered[-1],PALETTE_PRESETS["Aurora"])
                self.assertEqual(store.load().custom_palettes,{"Shared":PALETTE_PRESETS["Aurora"]})
                self.assertEqual(store.load().palette_name,"Shared")
                confirmed=next(s for s in bridge.states if s["palette_ack"]==1)
                self.assertFalse(confirmed["palette_error"])
        finally:
            wf.pygame.quit()
            if old is None: os.environ.pop("SDL_VIDEODRIVER",None)
            else: os.environ["SDL_VIDEODRIVER"]=old

    def test_settings_requests_redraw_while_paused_and_acknowledge_actual_state(self):
        class Bridge:
            def __init__(self):
                self.stage=0
                self.states=[]
            def open(self): return False
            def send(self,state): self.states.append(state)
            def messages(self):
                self.stage+=1
                if self.stage==3:
                    yield {"action":"pause"}
                if self.stage==4:
                    yield {"action":"set","settings":{"grid":False},"request_id":1}
                if self.stage==5:
                    yield {"action":"set","settings":{"grid":True},"request_id":2}
                if self.stage==6:
                    yield {"action":"set","settings":{key:False for key in EFFECTS},"request_id":3}
                if 7 <= self.stage <= 12:
                    yield {"action":"set","settings":{"geometry":(*GEOMETRIES[1:],"flat")[self.stage-7]},
                           "request_id":self.stage-3}
                if self.stage==13:
                    yield {"action":"quit"}
            def close(self): pass
        bridge=Bridge()
        frames={}
        original=wf.present_frame
        def snapshot(renderer,ctx,t,dt,f):
            result=original(renderer,ctx,t,dt,f)
            if result:
                frames[bridge.stage]=(t,f.wave.copy(),renderer.effective_effects(),
                    renderer.framebuffer.read(components=3,alignment=1),renderer.geometry)
            return result
        old=os.environ.get("SDL_VIDEODRIVER")
        wf.pygame.quit()
        os.environ["SDL_VIDEODRIVER"]=os.environ.get("WAVEFIELD_TEST_SDL_DRIVER", "offscreen")
        try:
            with tempfile.TemporaryDirectory() as tmp, patch.object(wf,"present_frame",side_effect=snapshot):
                store=SettingsStore(Path(tmp)/"settings.json")
                args=argparse.Namespace(demo=True,source=None,display=None,fps=30,render_height=540,fullscreen=False)
                run_desktop(wf,args,store=store,bridge=bridge)
                # Same exact time and waveform sample, different real rendered
                # pixels. Re-enabling grid reproduces the last visible frame.
                for stage in range(4,13):
                    self.assertEqual(frames[2][0],frames[stage][0])
                    np.testing.assert_array_equal(frames[2][1],frames[stage][1])
                self.assertNotEqual(frames[2][3],frames[4][3])
                self.assertEqual(frames[2][3],frames[5][3])
                self.assertTrue(all(not v for v in frames[6][2].values()))
                self.assertEqual(tuple(frames[i][4] for i in range(6,13)),
                                 (*GEOMETRIES,"flat"))
                self.assertEqual(len(set(frames[i][3] for i in range(6,12))),len(GEOMETRIES))
                self.assertEqual(frames[6][3],frames[12][3])
                for request_id in range(1,10):
                    confirmed=[x for x in bridge.states if x["settings_ack"]==request_id and not x["frame_pending"]]
                    self.assertTrue(confirmed,request_id)
                    self.assertEqual(confirmed[-1]["effects"],frames[request_id+3][2])
                    self.assertEqual(confirmed[-1]["settings"]["geometry"],frames[request_id+3][4])
                self.assertTrue(all(not getattr(store.load(),key) for key in EFFECTS))
        finally:
            wf.pygame.quit()
            if old is None: os.environ.pop("SDL_VIDEODRIVER",None)
            else: os.environ["SDL_VIDEODRIVER"]=old

    def test_named_palette_commands_apply_live_and_only_confirm_durable_writes(self):
        class Bridge:
            def __init__(self): self.stage=0; self.states=[]
            def open(self): return False
            def send(self,state): self.states.append(state)
            def messages(self):
                self.stage+=1
                actions={
                    2: {"action":"set","settings":{"palette":{"wave":"#FF8844"}},"request_id":1},
                    3: {"action":"palette_save","name":"Sunset","request_id":2},
                    4: {"action":"palette_load","name":"Ice","request_id":3},
                    5: {"action":"palette_load","name":"Sunset","request_id":4},
                    6: {"action":"palette_save","name":"Failed","request_id":5},
                    7: {"action":"palette_rename","name":"Sunset","new_name":"Embers","request_id":6},
                    8: {"action":"reset"},
                    9: {"action":"quit"},
                }
                if self.stage in actions:
                    yield actions[self.stage]
            def close(self): pass
        class FailingStore(SettingsStore):
            def save(self,cfg):
                if "Failed" in cfg.custom_palettes:
                    raise OSError("Simulated disk failure")
                return super().save(cfg)
        bridge=Bridge()
        rendered={}
        original=wf.present_frame
        def inspect(renderer,ctx,t,dt,f):
            result=original(renderer,ctx,t,dt,f)
            if result:
                rendered[bridge.stage]=renderer.palette.copy()
            return result
        old=os.environ.get("SDL_VIDEODRIVER")
        wf.pygame.quit()
        os.environ["SDL_VIDEODRIVER"]=os.environ.get("WAVEFIELD_TEST_SDL_DRIVER", "offscreen")
        try:
            with tempfile.TemporaryDirectory() as tmp, patch.object(wf,"present_frame",side_effect=inspect):
                store=FailingStore(Path(tmp)/"settings.json")
                args=argparse.Namespace(demo=True,source=None,display=None,fps=30,render_height=540,fullscreen=False)
                run_desktop(wf,args,store=store,bridge=bridge)
                expected={**DEFAULT_PALETTE,"wave":"#FF8844"}
                self.assertEqual(rendered[3],expected)
                self.assertEqual(rendered[4],PALETTE_PRESETS["Ice"])
                self.assertEqual(rendered[5],expected)
                failure=next(s for s in bridge.states if s["palette_ack"]==5)
                self.assertTrue(failure["palette_error"])
                self.assertNotIn("Failed",failure["settings"]["custom_palettes"])
                self.assertEqual(store.load().custom_palettes,{"Embers":expected})
                self.assertEqual(store.load().palette,DEFAULT_PALETTE)
                self.assertEqual(store.load().palette_name,"Original")
        finally:
            wf.pygame.quit()
            if old is None: os.environ.pop("SDL_VIDEODRIVER",None)
            else: os.environ["SDL_VIDEODRIVER"]=old

    def test_desktop_loop_with_real_gl_and_live_settings(self):
        # No Tk window or audio hardware needed; run actual SDL desktop-mode
        # renderer and send the same commands the independent UI emits.
        class Bridge:
            def __init__(self):
                self.states=[]
                self.sent=False
                self.closed=False
                self.stage=0
            def open(self): return False
            def send(self,state): self.states.append(state)
            def messages(self):
                self.stage+=1
                if self.stage==2:
                    yield {"action":"set","settings":{"grid":False,"gain":1.5,"render_height":540,"fps":60,"palette":{"bass":"#34FF99","wave":"#FFAA66"},"spin_rest":24,"spin_speed":.65}}
                if self.stage==4: yield {"action":"fullscreen"}
                if self.stage==6: yield {"action":"windowed"}
                if self.stage==8: yield {"action":"pause"}
                if self.stage==10: yield {"action":"pause"}
                if self.stage==15: yield {"action":"quit"}
            def close(self): self.closed=True
        bridge=Bridge()
        old=os.environ.get("SDL_VIDEODRIVER")
        wf.pygame.quit()
        os.environ["SDL_VIDEODRIVER"]=os.environ.get("WAVEFIELD_TEST_SDL_DRIVER", "offscreen")
        try:
            with tempfile.TemporaryDirectory() as tmp:
                store=SettingsStore(Path(tmp)/"settings.json")
                args=argparse.Namespace(demo=True,source=None,display=None,fps=30,render_height=540,fullscreen=False)
                run_desktop(wf,args,store=store,bridge=bridge)
                self.assertTrue(bridge.closed)
                self.assertFalse(bridge.states[0]["fullscreen"])
                self.assertTrue(any(s["fullscreen"] for s in bridge.states))
                self.assertTrue(any(s["paused"] for s in bridge.states))
                self.assertFalse(store.load().grid)
                self.assertEqual(store.load().gain,1.5)
                self.assertEqual(store.load().fps,60)
                self.assertEqual(store.load().palette["bass"],"#34FF99")
                self.assertEqual(store.load().palette["wave"],"#FFAA66")
                self.assertEqual((store.load().spin_rest,store.load().spin_speed),(24,.65))
        finally:
            wf.pygame.quit()
            if old is None: os.environ.pop("SDL_VIDEODRIVER",None)
            else: os.environ["SDL_VIDEODRIVER"]=old

if __name__=="__main__":
    unittest.main()
