import unittest
import math
from unittest.mock import Mock, call, patch

import moderngl as gl
import numpy as np

import wavefield as wf

from wavefield import (AudioAnalyzer, Renderer, demo_features, Features,
                       WaveHistory, ParticleField, SpectrumPulses, RIPPLE_SPEED, RIPPLE_LIFETIME, RIPPLE_TRAIL, RIPPLE_DISTANCE, NEAR_Z,
                       SPECTRUM_LANES, SPECTRUM_EDGES, PULSE_LAUNCH_GAP, spectrum_levels,
                       SPECTRUM_FIRST_LANE, SPECTRUM_COLORS, SPECTRUM_COLOR_STOPS, PALETTE_GLSL, IMPACT_TRAVEL_TIME, IMPACT_DURATION,
                       ImpactAfterglow, AFTERGLOW_LIFETIME, AFTERGLOW_DEPOSIT,
                       HISTORY, RATE, STAMP_HZ, STAMP_ROWS, WAVE_POINTS,
                       WAVE_Z, HEIGHT_SCALE, SCROLL_SPEED, FIELD, APPROACH_WIDTH, GRID_VS, WAVE_VS,
                       LIGHT_KERNEL, STAMP_SPACING, VISIBLE_HISTORY_ROWS, smooth_signal,
                       peak_indices, stamped_wave)


class WindowLifecycleTests(unittest.TestCase):
    def test_focus_changes_and_fullscreen_toggles_keep_one_context(self):
        pg = wf.pygame
        args = wf.parse_args
        # Drive the real application's loop with synthetic SDL events.
        # Visibility is independent of keyboard and mouse focus.
        events = [
            [pg.event.Event(pg.WINDOWLEAVE), pg.event.Event(pg.WINDOWFOCUSLOST)],
            [pg.event.Event(pg.WINDOWMINIMIZED)],
            [pg.event.Event(pg.WINDOWRESTORED), pg.event.Event(pg.WINDOWFOCUSGAINED)],
            [pg.event.Event(pg.KEYDOWN, key=pg.K_F11)],
            [pg.event.Event(pg.KEYDOWN, key=pg.K_F11)],
            [pg.event.Event(pg.QUIT)],
        ]
        with (patch("sys.argv", ["wavefield.py", "--demo", "--fullscreen", "--display", "1"]),
              patch.object(wf.faulthandler, "enable"),
              patch.object(pg, "display") as display,
              patch.object(pg, "event") as event,
              patch.object(pg, "mouse") as mouse,
              patch.object(pg, "time") as clock,
              patch.object(pg, "quit"),
              patch("pygame._sdl2.video.Window") as window_class,
              patch.object(wf.gl, "create_context") as create_context,
              patch.object(wf, "Renderer") as renderer_class):
            window = window_class.from_display_module.return_value
            ctx = create_context.return_value
            ctx.info = {}
            renderer = renderer_class.return_value
            display.get_desktop_sizes.return_value = [(1920, 1080), (3840, 2160)]
            display.get_active.side_effect = [True, False, True, True, True]
            display.get_window_size.side_effect = [(3840, 2160), (3840, 2160),
                                                   (1280, 720), (3840, 2160)]
            event.get.side_effect = events
            wf.run(args())
            display.set_mode.assert_called_once_with(
                (1280, 720), pg.OPENGL | pg.DOUBLEBUF | pg.RESIZABLE, display=1)
            create_context.assert_called_once_with(require=330)
            window_class.from_display_module.assert_called_once()
            self.assertEqual(window.method_calls, [
                call.set_fullscreen(desktop=True), call.set_windowed(),
                call.set_fullscreen(desktop=True)])
            self.assertEqual(mouse.set_visible.call_args_list,
                             [call(False), call(True), call(False)])
            self.assertEqual(event.set_grab.call_args_list, [call(False)] * 3)
            # Render while unfocused, skip minimized, resume, and render
            # through both mode toggles without rebuilding the renderer.
            renderer_class.assert_called_once_with(ctx, 1080)
            self.assertEqual([c.args[0] for c in renderer.render.call_args_list],
                             [(3840, 2160), (3840, 2160), (1280, 720), (3840, 2160)])
            self.assertTrue(all(c.args[-1] is ctx.screen
                                for c in renderer.render.call_args_list))
            self.assertEqual(display.flip.call_count, 4)
            ctx.release.assert_called_once()

    def test_zero_size_drawable_is_skipped(self):
        with patch.object(wf.pygame, "display") as display:
            display.get_active.return_value = True
            display.get_window_size.return_value = (1920, 0)
            renderer, ctx = Mock(), Mock()
            wf.present_frame(renderer, ctx, 1.0, 1/30, None)
            renderer.render.assert_not_called()
            display.flip.assert_not_called()

    def test_minimize_during_swap_is_recoverable(self):
        with patch.object(wf.pygame, "display") as display:
            display.get_active.side_effect = [True, False, True]
            display.get_window_size.return_value = (1280, 720)
            display.flip.side_effect = [wf.pygame.error("minimized"), None]
            renderer, ctx = Mock(), Mock()
            wf.present_frame(renderer, ctx, 1.0, 1/30, None)
            wf.present_frame(renderer, ctx, 1.1, 1/30, None)
            self.assertEqual(renderer.render.call_count, 2)
            self.assertEqual(display.flip.call_count, 2)

    def test_visible_swap_failure_is_not_silenced(self):
        with patch.object(wf.pygame, "display") as display:
            display.get_active.return_value = True
            display.get_window_size.return_value = (1280, 720)
            display.flip.side_effect = wf.pygame.error("unexpected swap failure")
            with self.assertRaisesRegex(wf.pygame.error, "unexpected swap failure"):
                wf.present_frame(Mock(), Mock(), 1.0, 1/30, None)


class AudioTests(unittest.TestCase):
    def test_silence(self):
        a = AudioAnalyzer()
        for i in range(30):
            f = a.update(np.zeros(HISTORY, dtype="f4"), i, 1 / 30, i / 30)
            self.assertFalse(f.onset)
            self.assertEqual(f.rms, 0.0)
            self.assertTrue(np.all(f.spectrum == 0))
            self.assertTrue(np.all(f.wave == 0))
            self.assertTrue(np.all(f.raw_wave == 0))

    def test_scope_preserves_bipolar_tone(self):
        t = np.arange(HISTORY) / RATE
        for tone in (82, 220, 440):
            a = AudioAnalyzer()
            pcm = (0.3 * np.sin(2 * np.pi * tone * t)).astype("f4")
            for i in range(20):
                f = a.update(pcm, i, 1 / 30, i / 30)
            self.assertGreater(f.wave.max(), 0.95)
            self.assertLess(f.wave.min(), -0.95)
            crossings = np.count_nonzero((f.wave[:-1] <= 0) & (f.wave[1:] > 0))
            self.assertLessEqual(abs(crossings - 1536 * tone / RATE), 1.1)

    def test_smoothing_preserves_broad_wave_and_removes_jagged_detail(self):
        t = np.arange(HISTORY) / RATE
        bass = (0.32 * np.sin(2 * np.pi * 110 * t)).astype("f4")
        noisy = bass + 0.13*np.sin(2*np.pi*2400*t).astype("f4")
        # The filter retains bass amplitude and low-frequency polarity,
        # but removes the little fast oscillations before display sampling.
        smooth_bass = smooth_signal(bass, LIGHT_KERNEL)
        smooth_mixed = smooth_signal(noisy, LIGHT_KERNEL)
        region = slice(128, -128)
        self.assertGreater(np.max(smooth_bass[region]), 0.29)
        self.assertLess(np.min(smooth_bass[region]), -0.29)
        self.assertLess(np.max(np.abs(smooth_bass[region] - smooth_mixed[region])), 0.001)

        analyzer = AudioAnalyzer()
        for i in range(60):
            f = analyzer.update(noisy, i, 1/30, i/30)
        raw_roughness = np.mean(np.abs(np.diff(f.raw_wave, n=2)))
        light_roughness = np.mean(np.abs(np.diff(f.wave, n=2)))
        self.assertLess(light_roughness, raw_roughness * 0.08)
        self.assertGreater(f.wave.max(), 0.9)
        self.assertLess(f.wave.min(), -0.9)
        self.assertGreater(np.max(np.abs(f.raw_wave - f.wave)), 0.2)
        self.assertAlmostEqual(f.rms, np.sqrt(np.mean(noisy[-2048:]**2)), places=6)

    def test_rms_and_beats_still_use_raw_audio(self):
        analyzer = AudioAnalyzer()
        offset = np.arange(-HISTORY, 0) / RATE
        for i in range(120):
            t = i / 30
            x = t + offset
            env = 0.02 + 0.55 * np.exp(-((x % 0.55) / 0.055)**2)
            pcm = (np.sin(2*np.pi*82*x)*env + 0.025*np.sin(2*np.pi*2400*x)).astype("f4")
            f = analyzer.update(pcm, i, 1/30, t)
            self.assertAlmostEqual(f.rms, np.sqrt(np.mean(pcm[-2048:]**2)), places=6)
        self.assertGreater(analyzer.onset_count, 2)

    def test_bass_onsets(self):
        a = AudioAnalyzer()
        onsets = 0
        offset = np.arange(-HISTORY, 0) / RATE
        for i in range(180):
            t = i / 30
            x = t + offset
            env = 0.02 + 0.55 * np.exp(-((x % 0.55) / 0.055)**2)
            signal = (np.sin(2 * np.pi * 82 * x) * env).astype("f4")
            f = a.update(signal, i, 1 / 30, t)
            self.assertEqual(f.wave.shape, (512,))
            self.assertTrue(np.isfinite(f.wave).all())
            onsets += f.onset
        self.assertGreater(onsets, 5)
        self.assertLess(onsets, 15)


class ParticleTests(unittest.TestCase):
    def test_motes_spawn_at_exact_impact_height_not_contour_peaks(self):
        profile = np.sin(np.linspace(0,8*np.pi,WAVE_POINTS)).astype("f4")
        features = Features(profile,0.8,1.0,0.0,True,0.12)
        field = ParticleField()
        gain = 1.25
        self.assertEqual(len(field.update(0,0,WAVE_Z,features,gain)),0)
        points = [(-3,1.0),(6,.95)]
        data = field.update(.01,.01,WAVE_Z,features,gain,points)
        actual_profile = stamped_wave(profile,gain)
        self.assertEqual(len(data),len(points))
        self.assertEqual(data.shape[1],6)
        self.assertTrue(np.all(data[:,3] == 0))
        for i,(x,power) in enumerate(points):
            y = np.interp(x,np.linspace(-12,12,WAVE_POINTS),actual_profile)*HEIGHT_SCALE
            np.testing.assert_allclose(field.pos[i],[x,y,WAVE_Z],atol=1e-5)
        # Subsequent high beat energy without a new arrival cannot emit.
        field.update(.3,.31,WAVE_Z,features,gain)
        self.assertEqual(np.count_nonzero(field.life>0),2)

    def test_motes_retain_their_birth_lane_color_as_they_drift(self):
        field = ParticleField()
        f = Features(np.zeros(WAVE_POINTS,dtype="f4"),.5,0,0,False,.12)
        born = field.update(0,0,WAVE_Z,f,arrivals=[(-8,1),(8,1)])
        np.testing.assert_array_equal(born[:,5],[2,18])
        later = field.update(1,1,WAVE_Z,f)
        np.testing.assert_array_equal(later[:,5],born[:,5])
        self.assertTrue(np.any(later[:,:3]!=born[:,:3]))
        self.assertGreater(SPECTRUM_COLORS[0,0],SPECTRUM_COLORS[0,2])
        self.assertGreater(SPECTRUM_COLORS[-1,2],SPECTRUM_COLORS[-1,0])

    def test_mote_drift_is_frame_rate_independent(self):
        wave = np.sin(np.linspace(0, 6*np.pi, WAVE_POINTS)).astype("f4")
        f = Features(wave, .75, 1.0, 0, True, .1)
        quiet = Features(np.zeros(WAVE_POINTS, dtype="f4"), 0, 0, 10, False, 0)
        a, b = ParticleField(), ParticleField()
        start = a.update(0, 0, WAVE_Z, f, arrivals=[(0,1)])
        b.update(0, 0, WAVE_Z, f, arrivals=[(0,1)])
        a1 = a.update(0.4, 0.4, WAVE_Z, quiet)
        for i in range(1, 13):
            b1 = b.update(1/30, i/30, WAVE_Z, quiet)
        np.testing.assert_allclose(a1, b1, atol=5e-6)
        self.assertTrue(np.all(a1[:,1] > start[:,1]))
        self.assertTrue(np.all(a1[:,2] < start[:,2]))
        self.assertTrue(np.isfinite(a1).all())
        self.assertEqual(len(a.update(8, 8.4, WAVE_Z, quiet)), 0)

    def test_beats_breathe_mote_brightness_without_launching_bursts(self):
        wave = np.sin(np.linspace(0, 8*np.pi, WAVE_POINTS)).astype("f4")
        beat = Features(wave, .7, 1.0, 0, True, .1)
        ambient = Features(wave, .7, 0, 0.4, False, .1)
        a, b = ParticleField(), ParticleField()
        burst = a.update(0, 0, WAVE_Z, beat, arrivals=[(0,1)])
        regular = b.update(0, 0, WAVE_Z, ambient, arrivals=[(0,1)])
        self.assertEqual(len(burst), len(regular))
        ao = a.update(.3, .3, WAVE_Z, beat)
        bo = b.update(.3, .3, WAVE_Z, ambient)
        np.testing.assert_allclose(ao[:,:3], bo[:,:3])
        self.assertTrue(np.all(ao[:,3] > bo[:,3]))
        for i in range(1, 120):
            data = a.update(.4, .4*i+.3, WAVE_Z, beat)
            self.assertLessEqual(len(data), 1)

    def test_silence_does_not_create_particles(self):
        field = ParticleField()
        quiet = Features(np.zeros(WAVE_POINTS, dtype="f4"), 0.0, 0.0, 10.0, False, 0.0)
        for i in range(60):
            field.update(1/30, i/30, WAVE_Z, quiet)
        self.assertFalse(np.any(field.life > 0))


class SpectrumPulseTests(unittest.TestCase):
    @staticmethod
    def features(*lanes, amplitude=.15, beat=False):
        spectrum = np.zeros(SPECTRUM_LANES, dtype="f4")
        spectrum[list(lanes)] = amplitude
        return Features(np.zeros(WAVE_POINTS,dtype="f4"), .5, float(beat), 0,
                        beat, .12, spectrum=spectrum)

    def test_frequency_bands_come_from_unfiltered_pcm(self):
        x = np.arange(HISTORY)/RATE
        for lane in (2, 6, 10, 15, 18):
            freq = np.sqrt(SPECTRUM_EDGES[lane]*SPECTRUM_EDGES[lane+1])
            pcm = (.25*np.sin(2*np.pi*freq*x)).astype("f4")
            levels = spectrum_levels(pcm)
            self.assertEqual(np.argmax(levels),lane)
            a = AudioAnalyzer()
            np.testing.assert_array_equal(a.update(pcm,0,1/30,0).spectrum,levels)
            tracker = SpectrumPulses()
            tracker.advance(0,a.update(pcm,1,1/30,1/30))
            self.assertEqual(tracker.events[0][1],lane)

    def test_single_crossing_only_energizes_its_own_lane(self):
        r = SpectrumPulses()
        self.assertTrue(np.all(r.advance(0,self.features(beat=True)) == 0))
        p = r.advance(.1,self.features(7))
        self.assertEqual(len(r.events),1)
        self.assertEqual(r.events[0][1],7)
        self.assertGreater(p[7,:,0].max(),.9)
        self.assertFalse(np.any(np.delete(p,7,axis=0)))
        r.advance(.1,self.features(7))
        self.assertEqual(len(r.events),1)
        for dt in (.1, .25, .5, RIPPLE_DISTANCE/RIPPLE_SPEED):
            p = r.advance(.1+dt,self.features())
            center = r.distance[np.argmax(p[7,:,0])]
            self.assertAlmostEqual(center,dt*RIPPLE_SPEED,delta=.02)
            self.assertGreater(p[7,:,0].max(),.9)
            self.assertTrue(np.all(p[7,r.distance>center+.02,1] == 0))
            self.assertGreater(p[7,:,1].max(),.5)
            self.assertTrue(np.all(p[7,r.distance<center-RIPPLE_TRAIL-.02,1] == 0))
        self.assertTrue(np.all(r.advance(.1+RIPPLE_LIFETIME+.01,self.features()) == 0))
        self.assertFalse(r.events)

    def test_distinct_crossings_launch_at_distinct_times_and_positions(self):
        r = SpectrumPulses()
        r.advance(0,self.features(5))
        r.advance(.25,self.features(12))
        profile = r.advance(.45,self.features()).copy()
        self.assertEqual([(t,lane) for t,lane,power in r.events],[(0,5),(.25,12)])
        self.assertGreater(profile[5,:,0].max(),.9)
        self.assertGreater(profile[12,:,0].max(),.9)
        self.assertGreater(r.distance[np.argmax(profile[5,:,0])],
                           r.distance[np.argmax(profile[12,:,0])]+2)
        self.assertFalse(np.any(np.delete(profile,[5,12],axis=0)))

    def test_broadband_crossings_are_sparse_and_staggered(self):
        r = SpectrumPulses()
        r.advance(0,self.features(*range(0,SPECTRUM_LANES,2)))
        self.assertLessEqual(len(r.events),3)
        self.assertGreater(len(r.events),1)
        self.assertTrue(np.all(np.diff([t for t,lane,p in r.events]) >= PULSE_LAUNCH_GAP-1e-8))
        self.assertEqual(np.count_nonzero(r.profile[:,:,0].max(axis=1)),1)

    def test_sustained_band_does_not_repeat_until_it_rearms(self):
        r = SpectrumPulses()
        r.advance(0,self.features(10))
        for i in range(1,91):
            r.advance(i/30,self.features(10))
            self.assertTrue(all(t == 0 for t,lane,power in r.events))
        self.assertFalse(r.events)
        r.advance(3.1,self.features())
        r.advance(3.4,self.features(10,amplitude=.45))
        self.assertEqual([(t,lane) for t,lane,p in r.events],[(3.4,10)])

    def test_impact_is_exactly_at_arrival_and_expires_without_retriggering(self):
        r = SpectrumPulses()
        r.advance(0,self.features(8))
        r.advance(.16,self.features(12))
        before = IMPACT_TRAVEL_TIME-.001
        r.advance(before,self.features())
        self.assertEqual(len(r.impacts(before)),0)
        self.assertEqual(r.arrivals,[])
        arrival = IMPACT_TRAVEL_TIME
        r.advance(arrival,self.features())
        impact = r.impacts(arrival)
        self.assertEqual(impact.shape,(1,4))
        self.assertEqual(len(r.arrivals),1)
        self.assertEqual(r.arrivals[0][0],SPECTRUM_FIRST_LANE+8)
        r.advance(arrival,self.features())
        self.assertEqual(r.arrivals,[])
        self.assertEqual(impact[0,0],SPECTRUM_FIRST_LANE+8)
        self.assertAlmostEqual(impact[0,1],0.0,places=5)
        np.testing.assert_array_equal(r.impacts(arrival),impact)
        overlap = arrival+.17
        r.advance(overlap,self.features())
        data = r.impacts(overlap)
        self.assertEqual(len(data),2)
        np.testing.assert_allclose(data[:,0],[SPECTRUM_FIRST_LANE+8,SPECTRUM_FIRST_LANE+12])
        np.testing.assert_allclose(data[:,1],[.17/IMPACT_DURATION,.01/IMPACT_DURATION],atol=1e-6)
        end = arrival+.16+IMPACT_DURATION+.001
        r.advance(end,self.features())
        self.assertEqual(len(r.impacts(end)),0)
        self.assertEqual(len(r.events),0)

    def test_live_pcm_notes_trigger_different_lanes(self):
        a = AudioAnalyzer()
        r = SpectrumPulses()
        offset = np.arange(-HISTORY,0)/RATE
        seen = set()
        for i in range(120):
            t = i/30
            x = t+offset
            pcm = np.zeros(HISTORY)
            for lane, start in ((4,.5),(10,1.5),(16,2.5)):
                freq = np.sqrt(SPECTRUM_EDGES[lane]*SPECTRUM_EDGES[lane+1])
                pcm += .28*np.sin(2*np.pi*freq*x)*np.exp(-((x-start)/.10)**2)
            f = a.update(pcm.astype("f4"),i,1/30,t)
            r.advance(t,f)
            seen.update(lane for when,lane,power in r.events)
        self.assertTrue({4,10,16}.issubset(seen),seen)


class AfterglowTests(unittest.TestCase):
    def test_afterglow_stamps_only_hit_lane_and_advects_with_grid(self):
        g = ImpactAfterglow()
        self.assertTrue(np.all(g.advance(0)==0))
        hit = (.5,8,1.0)
        g.advance(.5,[hit])
        g.advance(.5,[hit])
        self.assertEqual(len(g.events),1)
        a = g.advance(1.5).copy()
        b = g.advance(2.2).copy()
        self.assertGreater(a[8].max(),.45)
        self.assertLess(b[8].max(),a[8].max())
        self.assertTrue(np.all(np.delete(a,8,axis=0)==0))
        self.assertTrue(np.all(np.delete(b,8,axis=0)==0))
        da = g.distance[np.argmax(a[8])]
        db = g.distance[np.argmax(b[8])]
        self.assertAlmostEqual(db-da,.7*SCROLL_SPEED,delta=.04)
        self.assertTrue(np.all(a[8,g.distance>SCROLL_SPEED]==0))
        self.assertTrue(np.all(a[8,g.distance<(1-AFTERGLOW_DEPOSIT)*SCROLL_SPEED]==0))
        self.assertTrue(np.all(g.advance(.5+AFTERGLOW_LIFETIME+.001)==0))
        self.assertFalse(g.events)

    def test_independent_arrivals_leave_distinct_traces_and_rewind_clears(self):
        g = ImpactAfterglow()
        g.advance(1,[(1,6,.9)])
        g.advance(1.3,[(1.3,12,1.0)])
        data = g.advance(1.9)
        self.assertGreater(data[6].max(),0)
        self.assertGreater(data[12].max(),0)
        self.assertGreater(g.distance[np.argmax(data[6])],
                           g.distance[np.argmax(data[12])])
        self.assertFalse(np.any(np.delete(data,[6,12],axis=0)))
        self.assertTrue(np.all(g.advance(0)==0))
        self.assertFalse(g.events)


class HistoryTests(unittest.TestCase):
    def test_history_keeps_original_shape_and_color(self):
        history = WaveHistory()
        first = Features(np.full(WAVE_POINTS, 0.45, dtype="f4"),
                         0.6, 0.8, 0.0, True, 0.12)
        second = Features(np.zeros(WAVE_POINTS, dtype="f4"),
                          0.1, 0.0, 0.3, False, 0.01)
        history.advance(0.0, first, 1.0)
        row = history.head
        original = history.rows[row].copy()
        for i in range(1, 61):
            history.advance(i / STAMP_HZ, second, 2.0)
        np.testing.assert_array_equal(history.rows[row], original)
        np.testing.assert_allclose(original[WAVE_POINTS//2], [0.45, 0.6, 0.8])
        self.assertEqual(history.count, 61)
        np.testing.assert_allclose(history.rows[history.head][WAVE_POINTS//2],
                                   [0.0, 0.1, 0.0])

    def test_ring_wrap_and_gap_reset(self):
        history = WaveHistory()
        f = demo_features(0.1, 0.0)
        for i in range(STAMP_ROWS+5):
            history.advance(i / STAMP_HZ, f, 1.0)
        self.assertEqual(history.count, STAMP_ROWS)
        self.assertEqual(history.head, 4)
        history.advance(40.0, f, 1.0)
        self.assertEqual(history.count, 1)


class OrientationTests(unittest.TestCase):
    def test_only_rising_outer_spectrum_groups_steer_wobble(self):
        m = wf.MusicOrientation()
        wave = np.zeros(WAVE_POINTS,dtype="f4")
        mid = np.zeros(SPECTRUM_LANES,dtype="f4")
        mid[10] = .08
        m.advance(0, Features(wave,.6,0,0,False,.1,spectrum=mid))
        m.next_spin = math.inf  # isolate banking from full-turn tests
        angles = []
        for i in range(1, 330):
            spectrum = mid.copy()
            # Even strong, changing center energy and repeated bass-onset
            # flags cannot steer the bank. Only the actual end lanes do.
            spectrum[10] = .6 if i%15 == 0 else .08
            if 60 <= i < 90:
                spectrum[0] = .16
            if 165 <= i < 195:
                spectrum[-1] = .16
            f = Features(wave,.7,float(i%15==0),0,i%15==0,.1,spectrum=spectrum)
            angles.append(m.advance(i/30,f))
        self.assertEqual(max(abs(np.asarray(angles[:59]))),0.0)
        self.assertGreater(max(angles[59:150]),.12)
        self.assertLess(min(angles[164:260]),-.12)
        self.assertLessEqual(max(abs(np.asarray(angles))),wf.MAX_ROLL)
        self.assertLess(max(abs(np.diff(angles))),.035)
        quiet = Features(wave,0,0,10,False,0,spectrum=np.zeros_like(mid))
        for i in range(330, 600):
            m.advance(i/30,quiet)
        self.assertLess(abs(m.angle),.001)

    def test_equal_rises_at_both_ends_do_not_create_arbitrary_bank(self):
        m = wf.MusicOrientation()
        wave = np.zeros(WAVE_POINTS,dtype="f4")
        for i in range(240):
            spectrum = np.zeros(SPECTRUM_LANES,dtype="f4")
            if i >= 30:
                spectrum[0] = spectrum[-1] = .2
            m.advance(i/30,Features(wave,.6,0,0,False,.1,spectrum=spectrum))
            m.next_spin = math.inf
        self.assertAlmostEqual(m.bank,0.0)
        self.assertAlmostEqual(m.lean,0.0)

    def test_strong_new_beat_triggers_slow_complete_turn_and_rest(self):
        motion = wf.MusicOrientation()
        base = Features(np.zeros(WAVE_POINTS, dtype="f4"), .55, 0.1, 1, False, .08)
        onset = Features(base.wave, .78, 1, 0, True, .20)
        # Regular modest beats establish a tempo, without initiating a spin.
        for i in range(120):
            f = Features(base.wave, .59, .85, 0, True, base.rms) if i in (24, 48, 72, 96) else base
            motion.advance(i/30, f)
        start = motion.advance(4.0, onset)
        front = motion.front_delta
        self.assertEqual(motion.spin_count, 1)
        self.assertEqual(motion.spin_started, 4.0)
        duration = motion.spin_duration
        direction = motion.spin_direction
        self.assertGreaterEqual(duration, wf.SPIN_MIN_DURATION)
        self.assertLessEqual(duration, wf.SPIN_MAX_DURATION)
        self.assertAlmostEqual(duration/motion.beat_period, round(duration/motion.beat_period), places=6)
        samples = [start]
        # Mid-turn music can now change the duration. Verify the angle and
        # twist against the integrated phase, not a fixed wall-clock half.
        end = None
        for i in range(1, 500):
            t = 4+i/60
            samples.append(motion.advance(t, base))
            u = motion.spin_progress
            self.assertAlmostEqual(samples[-1], start+direction*2*np.pi*u*u*(3-2*u), places=6)
            self.assertAlmostEqual(motion.front_delta, front-direction*wf.SPIN_LAG*np.sin(np.pi*u)**2, places=6)
            if motion.spin_started is None:
                end = t
                break
        self.assertIsNotNone(end)
        self.assertGreaterEqual(end-4,wf.SPIN_MIN_DURATION-1e-6)
        self.assertLessEqual(end-4,wf.SPIN_MAX_DURATION+1/60)
        self.assertAlmostEqual(samples[-1], start+direction*2*np.pi, places=6)
        self.assertAlmostEqual(motion.front_delta, front, places=6)
        self.assertTrue(np.all(direction*np.diff(samples) >= -1e-10))
        self.assertLess(np.max(np.abs(np.diff(samples))), .055)
        # Merely passing the cooldown with steady music cannot cause a turn.
        for i in range(1, 361):
            motion.advance(end+i/30, base)
            self.assertEqual(motion.spin_count, 1)
        second = motion.advance(end+12.1, onset)
        self.assertEqual(motion.spin_count, 2)
        self.assertAlmostEqual(motion.spin_started,end+12.1)
        self.assertTrue(math.isfinite(second))

    def test_new_swell_can_trigger_but_disable_finishes_then_levels(self):
        motion = wf.MusicOrientation()
        base = Features(np.zeros(WAVE_POINTS, dtype="f4"), .55, 0, 0, False, .08)
        loud = Features(base.wave, .9, 0, 0, False, .22)
        # A change from the established bed to a strong sustained section.
        for i in range(120):
            motion.advance(i/30, base)
        for i in range(120, 155):
            motion.advance(i/30, loud)
        self.assertEqual(motion.spin_count, 1)
        start = motion.spin_started
        duration = motion.spin_duration
        direction = motion.spin_direction
        for i in range(155, 750):
            motion.advance(i/30, loud, enabled=False)
        self.assertEqual(motion.spin_count, 1)
        self.assertIsNone(motion.spin_started)
        self.assertAlmostEqual(motion.turn_offset, direction*2*np.pi)
        self.assertLess(abs(motion.angle-direction*2*np.pi), .001)
        self.assertLess(abs(motion.front_delta), .001)
        self.assertLess(start+duration, 750/30)

    def test_steady_audio_does_not_spin_but_compressed_regular_beats_do(self):
        m = wf.MusicOrientation()
        f = Features(np.zeros(WAVE_POINTS,dtype="f4"), .9, 0, 0, False, .075)
        for i in range(300):
            m.advance(i/30,f)
        self.assertEqual(m.spin_count,0)
        self.assertAlmostEqual(m.angle,0.0)
        # Constant RMS and spectrum, with normal (not unusually strong)
        # isolated beat events: the old controller could never turn here.
        starts = []
        for i in range(300,1260):
            beat = i%18==0
            count = m.spin_count
            m.advance(i/30, Features(f.wave,.6,float(beat),0,beat,.075))
            if m.spin_count > count:
                starts.append((i/30, m.spin_direction))
        self.assertGreaterEqual(len(starts),2)
        self.assertLess(starts[0][0]-10,5.0)
        self.assertEqual({d for _,d in starts},{-1,1})
        self.assertAlmostEqual(m.bank,0.0)

    def test_spectral_activity_can_trigger_turn_without_bass_onsets(self):
        m = wf.MusicOrientation()
        starts = []
        for i in range(900):
            spec = np.zeros(SPECTRUM_LANES,dtype="f4")
            spec[8+(i//5)%5]=.15
            f = Features(np.zeros(WAVE_POINTS,dtype="f4"),.6,0,0,False,.065,spectrum=spec)
            count = m.spin_count
            m.advance(i/30,f)
            if m.spin_count > count:
                starts.append(i/30)
        self.assertGreaterEqual(len(starts),2)
        self.assertLess(starts[0],10.0)
        self.assertAlmostEqual(m.bank,0.0)

    def test_random_spin_directions_balanced_and_not_bound_to_wobble(self):
        # A separate deterministic RNG makes this test repeatable while
        # everyday sessions get a different direction ordering.
        m = wf.MusicOrientation(spin_rng=np.random.default_rng(27))
        directions = []
        for i in range(40):
            # Strong one-sided lean would previously have biased every turn.
            m.bank_velocity = .7
            m.lean = .25
            directions.append(m.choose_spin_direction())
        self.assertEqual(directions.count(1),20)
        self.assertEqual(directions.count(-1),20)
        self.assertTrue(all(sum(directions[i:i+2]) == 0 for i in range(0,40,2)))
        self.assertTrue(any(a == b for a,b in zip(directions,directions[1:])))
        self.assertTrue(all(not (a == b == c)
                            for a,b,c in zip(directions,directions[1:],directions[2:])))

    def test_manual_spin_is_smooth_and_available_without_music(self):
        m = wf.MusicOrientation()
        quiet = Features(np.zeros(WAVE_POINTS,dtype="f4"),0,0,0,False,0)
        m.advance(0,quiet)
        m.request_spin()
        m.advance(.033,quiet)
        self.assertEqual(m.spin_count,1)
        direction = m.spin_direction
        # Repeated manual requests during the current turn should do nothing.
        m.request_spin()
        for i in range(2,300):
            m.advance(i/30,quiet)
        self.assertEqual(m.spin_count,1)
        self.assertAlmostEqual(m.turn_offset,direction*2*np.pi)
        m.request_spin()
        m.advance(10,quiet)
        self.assertEqual(m.spin_count,2)
        self.assertEqual(m.spin_direction,-direction)

    def test_synthetic_music_produces_reliable_spins_in_both_directions(self):
        a, m = AudioAnalyzer(), wf.MusicOrientation(spin_rng=np.random.default_rng(28))
        starts = []
        ended = []
        for i in range(1800):
            t = i/30
            f = a.update(wf.synthetic_pcm(t),i,1/30,t)
            count = m.spin_count
            was_spinning = m.spin_started is not None
            m.advance(t,f)
            if m.spin_count > count:
                starts.append((t,m.spin_direction))
                if ended:
                    self.assertGreaterEqual(t+1e-6,ended[-1]+wf.SPIN_REST)
            if was_spinning and m.spin_started is None:
                ended.append(t)
                duration = t-starts[-1][0]
                self.assertGreaterEqual(duration,wf.SPIN_MIN_DURATION-1e-6)
                self.assertLessEqual(duration,wf.SPIN_MAX_DURATION+1/30+1e-6)
        self.assertGreaterEqual(len(starts),3)
        self.assertLessEqual(len(starts),4)
        self.assertLess(starts[0][0],5.0)
        self.assertEqual({d for _,d in starts},{-1,1})

    def test_turn_duration_spans_quiet_to_intense_music(self):
        wave = np.zeros(WAVE_POINTS,dtype="f4")
        elapsed = []
        for energy,rms in ((.15,.025),(.5,.09),(.98,.23)):
            m = wf.MusicOrientation(spin_rng=np.random.default_rng(28))
            f = Features(wave,energy,0,0,False,rms)
            for i in range(90):
                m.advance(i/30,f)
            m.request_spin()
            m.advance(3,f)
            start = m.spin_started
            self.assertIsNotNone(start)
            for i in range(91,360):
                t = i/30
                m.advance(t,f)
                if m.spin_started is None:
                    break
            self.assertIsNone(m.spin_started)
            elapsed.append(t-start)
            self.assertAlmostEqual(m.turn_offset,m.spin_direction*2*np.pi)
            self.assertGreaterEqual(elapsed[-1],wf.SPIN_MIN_DURATION-1e-6)
            self.assertLessEqual(elapsed[-1],wf.SPIN_MAX_DURATION+1/30+1e-6)
        self.assertGreater(elapsed[0]-elapsed[1],.5)
        self.assertGreater(elapsed[1]-elapsed[2],.5)
        self.assertGreater(elapsed[0]-elapsed[2],1.7)

    def test_midspin_speed_changes_smoothly_with_music(self):
        wave = np.zeros(WAVE_POINTS,dtype="f4")
        soft = Features(wave,.15,0,0,False,.025)
        loud = Features(wave,.98,0,0,False,.23)
        m = wf.MusicOrientation(spin_rng=np.random.default_rng(28))
        for i in range(180):
            m.advance(i/60,soft)
        m.request_spin()
        m.advance(3,soft)
        direction = m.spin_direction
        rates, angles = [m.spin_rate],[m.angle]
        for i in range(1,600):
            f = loud if 60 <= i <= 185 else soft
            t = 3+i/60
            m.advance(t,f)
            rates.append(m.spin_rate)
            angles.append(m.angle)
            if m.spin_started is None:
                break
        self.assertIsNone(m.spin_started)
        self.assertGreater(rates[185],rates[59]+.03)
        self.assertLess(rates[-1],rates[185]-.02)
        self.assertLess(max(abs(np.diff(rates))),.006)
        self.assertTrue(np.all(direction*np.diff(angles) >= -1e-10))
        self.assertLess(max(abs(np.diff(angles))),.04)
        self.assertAlmostEqual(angles[-1]-angles[0],direction*2*np.pi)

    def test_rotation_speed_scales_music_driven_turn_duration(self):
        wave = np.zeros(WAVE_POINTS,dtype="f4")
        quiet = Features(wave,0,0,10,False,0)
        durations=[]
        for speed in (.5,1.,2.):
            m=wf.MusicOrientation(spin_rng=np.random.default_rng(7))
            m.configure_spin(10,speed)
            m.advance(0,quiet)
            m.request_spin()
            m.advance(1/60,quiet)
            start=m.spin_started
            for i in range(2,1000):
                t=i/60
                m.advance(t,quiet)
                if m.spin_started is None:
                    break
            self.assertIsNone(m.spin_started)
            self.assertAlmostEqual(m.turn_offset,m.spin_direction*2*np.pi)
            durations.append(t-start)
            self.assertAlmostEqual(m.spin_wait(),10)
        np.testing.assert_allclose(durations,[15.,7.5,3.75],atol=1/60)

    def test_rotation_rest_recalculates_eligibility_and_does_not_start_without_music(self):
        wave = np.zeros(WAVE_POINTS,dtype="f4")
        quiet = Features(wave,0,0,10,False,0)
        m=wf.MusicOrientation(spin_rng=np.random.default_rng(7))
        m.configure_spin(40,2.)
        m.advance(0,quiet)
        m.request_spin()
        m.advance(1/60,quiet)
        for i in range(2,300):
            t=i/60
            m.advance(t,quiet)
            if m.spin_started is None:
                break
        finished=t
        self.assertEqual(m.last_spin_finished,finished)
        self.assertAlmostEqual(m.next_spin,finished+40)
        m.configure_spin(2,2.)
        self.assertAlmostEqual(m.next_spin,finished+2)
        m.configure_spin(20,2.)
        self.assertAlmostEqual(m.next_spin,finished+20)
        m.configure_spin(0,2.)
        self.assertAlmostEqual(m.next_spin,finished)
        for i in range(1,181):
            m.advance(finished+i/60,quiet)
        self.assertEqual(m.spin_count,1)
        # Reset after a discontinuity must retain user rotation settings.
        m.advance(finished+10.,quiet)
        self.assertEqual(m.spin_rest,0)
        self.assertEqual(m.spin_speed,2.)
        self.assertAlmostEqual(m.next_spin,finished+10.+wf.SPIN_START_DELAY)

    def test_rotation_rest_changes_automatic_turn_count(self):
        wave=np.zeros(WAVE_POINTS,dtype="f4")
        counts=[]
        for rest in (0,10,30):
            m=wf.MusicOrientation(spin_rng=np.random.default_rng(7))
            m.configure_spin(rest,1.)
            finished=None
            for i in range(30*70):
                t=i/30
                beat=i%18==0
                f=Features(wave,.6,float(beat),0,beat,.075)
                was_active=m.spin_started is not None
                count=m.spin_count
                m.advance(t,f)
                if was_active and m.spin_started is None:
                    finished=t
                if m.spin_count>count and finished is not None:
                    self.assertGreaterEqual(t+1e-8,finished+rest)
            counts.append(m.spin_count)
        self.assertGreater(counts[0],counts[1])
        self.assertGreater(counts[1],counts[2])

    def test_speed_setting_changes_midspin_without_angle_discontinuity(self):
        wave=np.zeros(WAVE_POINTS,dtype="f4")
        f=Features(wave,.6,0,0,False,.075)
        m=wf.MusicOrientation(spin_rng=np.random.default_rng(7))
        for i in range(90):
            m.advance(i/60,f)
        m.request_spin()
        m.advance(1.5,f)
        start=m.angle
        direction=m.spin_direction
        for i in range(1,61):
            m.advance(1.5+i/60,f)
        prev_angle,prev_rate,progress=m.angle,m.spin_rate,m.spin_progress
        m.configure_spin(3,2.)
        self.assertEqual(m.angle,prev_angle)
        self.assertEqual(m.spin_rate,prev_rate)
        self.assertEqual(m.spin_progress,progress)
        m.advance(2.5+1/60,f)
        self.assertGreater(m.spin_rate,prev_rate)
        self.assertLess(m.spin_rate-prev_rate,.012)
        self.assertGreater(direction*(m.angle-prev_angle),0)
        self.assertLess(abs(m.angle-prev_angle),.06)
        rates=[m.spin_rate]
        for i in range(2,600):
            m.advance(2.5+i/60,f)
            rates.append(m.spin_rate)
            if m.spin_started is None:
                break
        self.assertIsNone(m.spin_started)
        self.assertGreater(max(rates),prev_rate*1.6)
        self.assertAlmostEqual(m.angle-start,direction*2*np.pi)
        self.assertAlmostEqual(m.next_spin,m.time+3)

    def test_history_interpolates_without_shortcut_or_jump_across_full_turn(self):
        h = WaveHistory()
        f = SpectrumPulseTests.features()
        h.advance(0, f, 1, 2*np.pi-.2)
        h.advance(2/STAMP_HZ, f, 1, 2*np.pi+.2)
        np.testing.assert_allclose(h.rolls[:3], [2*np.pi-.2, 2*np.pi, 2*np.pi+.2], atol=1e-6)
        before = h.rolls[:3].copy()
        for i in range(3, 120):
            h.advance(i/STAMP_HZ, f, 1, 2*np.pi-.5)
        np.testing.assert_array_equal(h.rolls[:3], before)

    def test_history_roll_interpolates_at_stamp_time_and_is_immutable(self):
        history = WaveHistory()
        f = SpectrumPulseTests.features()
        history.advance(0, f, 1, -.2)
        history.advance(2.4/STAMP_HZ, f, 1, .28)
        expected = history.rolls[:3].copy()
        np.testing.assert_allclose(expected, [-.2, 0, .2], atol=1e-6)
        for i in range(3, 120):
            history.advance(i/STAMP_HZ, f, 1, -.3)
        np.testing.assert_array_equal(history.rolls[:3], expected)
        self.assertAlmostEqual(history.current_roll, -.3)

    def test_motes_are_born_at_rotated_seam_and_keep_world_position(self):
        p = ParticleField()
        f = SpectrumPulseTests.features()
        x, angle = 7.0, .31
        p.update(0, 0, WAVE_Z, f, arrivals=[(x,1)], roll=angle)
        expected = (*wf.rotate_cross_section(x, 0, angle), WAVE_Z)
        np.testing.assert_allclose(p.birth[0], expected, atol=1e-6)
        p.update(.2, .2, WAVE_Z, f, roll=-angle)
        np.testing.assert_allclose(p.birth[0], expected, atol=1e-6)
        self.assertEqual(p.lane[0], x-SPECTRUM_FIRST_LANE)

    def test_incoming_twist_and_lane_coordinates_on_gpu(self):
        try:
            ctx = gl.create_standalone_context(require=330, backend="egl")
        except Exception as exc:
            self.skipTest(f"No headless EGL context: {exc}")
        try:
            r = Renderer(ctx, 720)
            target = ctx.simple_framebuffer((1, 1))
            target.use()
            f = SpectrumPulseTests.features()
            r.advance_history(0, f)
            r.wave_tex.use(0)
            r.history_tex.use(1)
            program = ctx.program(vertex_shader=GRID_VS, varyings=["world","local_x"])
            lane = 7.
            zs = np.linspace(WAVE_Z, NEAR_Z, 5, dtype="f4")
            points = np.column_stack((np.full(5,lane),zs)).astype("f4")
            buf = ctx.buffer(points.tobytes())
            out = ctx.buffer(reserve=5*16)
            vao = ctx.vertex_array(program, [(buf,"2f","in_xz")])
            u = (zs-WAVE_Z)/(NEAR_Z-WAVE_Z)
            smooth = u*u*(3-2*u)
            for angle, delta in ((.34, -.34*(1-wf.FRONT_ROLL_FRACTION)),
                                  (np.pi, -.65), (2*np.pi+.34, -.34*(1-wf.FRONT_ROLL_FRACTION))):
                uniforms = dict(wave_tex=0, history_tex=1, wave_z=WAVE_Z,
                                height_scale=HEIGHT_SCALE, near_z=NEAR_Z,
                                live_roll=angle, front_roll_delta=delta,
                                approach_width=APPROACH_WIDTH)
                for k, v in uniforms.items():
                    if k in program:
                        program[k].value = v
                vao.transform(out, mode=gl.POINTS, vertices=5)
                values = np.frombuffer(out.read(), dtype="f4").reshape(-1,4)
                expected_roll = angle+delta*smooth
                np.testing.assert_allclose(values[:,0], lane*np.cos(expected_roll), atol=1e-5)
                np.testing.assert_allclose(values[:,1], lane*np.sin(expected_roll), atol=1e-5)
                np.testing.assert_allclose(values[:,2], zs, atol=1e-5)
                np.testing.assert_allclose(values[:,3], lane, atol=1e-6)
            self.assertEqual(ctx.error, "GL_NO_ERROR")
        finally:
            ctx.release()


class GeometryTests(unittest.TestCase):
    def test_closed_ring_uniform_lanes_and_bounded_relief(self):
        for roll in (0., .9, math.tau+1.2):
            np.testing.assert_allclose(wf.cylinder_cross_section(-12,0,roll),
                                        wf.cylinder_cross_section(12,0,roll),atol=1e-6)
            lanes=np.arange(SPECTRUM_FIRST_LANE,SPECTRUM_FIRST_LANE+SPECTRUM_LANES)
            positions=np.array([wf.cylinder_cross_section(x*wf.CYLINDER_LANE_SCALE,0,roll)
                                for x in lanes])
            chords=np.linalg.norm(np.roll(positions,-1,axis=0)-positions,axis=1)
            np.testing.assert_allclose(chords,2*wf.CYLINDER_RADIUS*np.sin(np.pi/SPECTRUM_LANES),atol=1e-6)
        self.assertLess(math.hypot(*wf.cylinder_cross_section(3,2,0)),wf.CYLINDER_RADIUS)
        self.assertGreater(math.hypot(*wf.cylinder_cross_section(3,-2,0)),wf.CYLINDER_RADIUS)
        self.assertGreater(math.hypot(*wf.cylinder_cross_section(3,100,0)),1.)

    def test_dynamic_geometry_shapes_and_quiet_fracture(self):
        def point(mode,x,z,energy=0.,beat=0.):
            return np.array(wf.geometry_point(x,0,z,0,energy,beat,mode))
        # Vortex contracts with energy, narrows into the distance, and
        # winds its longitudinal wires around the axis.
        self.assertGreater(np.linalg.norm(point(2,0,WAVE_Z)[:2]),
                           np.linalg.norm(point(2,0,WAVE_Z,1,1)[:2]))
        self.assertGreater(np.linalg.norm(point(2,0,NEAR_Z)[:2]),
                           np.linalg.norm(point(2,0,WAVE_Z-20)[:2]))
        self.assertNotAlmostEqual(point(2,0,WAVE_Z)[0],point(2,0,NEAR_Z)[0])
        # Helix has an open screw-shaped trace, with depth and height variation.
        self.assertGreater(np.linalg.norm(point(3,-12,WAVE_Z)-point(3,12,WAVE_Z)),20.)
        self.assertNotAlmostEqual(point(3,0,WAVE_Z)[2],point(3,3,WAVE_Z)[2])
        # Fracture reunites in silence and separates musical bands when loud.
        for x in np.linspace(-12,12,49):
            np.testing.assert_allclose(point(4,x,WAVE_Z),point(0,x,WAVE_Z),atol=1e-6)
        self.assertGreater(np.linalg.norm(point(4,1.51,WAVE_Z,1,1)-point(4,1.49,WAVE_Z,1,1)),.3)
        # The gravity well falls inward; its inlet accelerates pulse motion.
        near,seam,deep=(point(5,0,z) for z in (NEAR_Z,WAVE_Z,WAVE_Z-20))
        self.assertGreater(abs(near[1]),abs(seam[1]))
        self.assertGreater(abs(seam[1]),abs(deep[1]))
        self.assertGreater(seam[2],deep[2])
        self.assertGreater(np.linalg.norm(point(5,0,WAVE_Z+.1)-seam),
                           np.linalg.norm(near-point(5,0,NEAR_Z-.1)))

    def test_cpu_and_gpu_geometry_transforms_agree(self):
        try:
            ctx=gl.create_standalone_context(require=330,backend="egl")
        except Exception as exc:
            self.skipTest(f"No headless EGL context: {exc}")
        try:
            target=ctx.simple_framebuffer((1,1))
            target.use()
            program=ctx.program(vertex_shader="#version 330\nin vec3 xyz; out vec3 position;\n"+wf.FIELD+"""
void main() {position=rotated_row(xyz.x,xyz.y,xyz.z,live_roll,vec2(energy,beat));}
""", varyings=["position"])
            xyz=np.array([(x,y,z) for x in (-12.,-7.3,-1.51,0.,1.51,5.,12.)
                          for y in (-2.,0.,2.) for z in (WAVE_Z-10,WAVE_Z,NEAR_Z)],dtype="f4")
            buf=ctx.buffer(xyz.tobytes())
            out=ctx.buffer(reserve=xyz.nbytes)
            vao=ctx.vertex_array(program,[(buf,"3f","xyz")])
            settings=dict(wave_z=WAVE_Z,cylinder_radius=wf.CYLINDER_RADIUS,
                          cylinder_relief=wf.CYLINDER_RELIEF,
                          cylinder_height_response=wf.CYLINDER_HEIGHT_RESPONSE)
            for k,v in settings.items():
                if k in program: program[k].value=v
            for mode in range(len(wf.GEOMETRIES)):
                program["geometry_mode"].value=float(mode)
                for angle,energy,beat in ((0.,0.,0.),(.73,.4,.2),(-2.5,1.,1.)):
                    for k,v in dict(live_roll=angle,energy=energy,beat=beat).items():
                        program[k].value=v
                    vao.transform(out,mode=gl.POINTS,vertices=len(xyz))
                    actual=np.frombuffer(out.read(),dtype="f4").reshape(-1,3)
                    expected=[wf.geometry_point(float(x),float(y),float(z),angle,energy,beat,mode)
                              for x,y,z in xyz]
                    np.testing.assert_allclose(actual,expected,atol=8e-6)
            self.assertEqual(ctx.error,"GL_NO_ERROR")
        finally:
            ctx.release()

    def test_all_motes_are_born_on_wire_and_drift_away(self):
        for mode in range(len(wf.GEOMETRIES)):
            particles=ParticleField()
            profile=np.linspace(-.7,.9,WAVE_POINTS,dtype="f4")
            f=Features(profile,.7,.8,0,False,.1)
            lane_x, roll=8.,.7
            particles.update(0,0,WAVE_Z,f,1.3,[(lane_x,1.)],roll,mode)
            x=lane_x*wf.CYLINDER_LANE_SCALE if wf.closed_geometry(mode) else lane_x
            y=np.interp(x,np.linspace(-12,12,WAVE_POINTS),stamped_wave(profile,1.3))*HEIGHT_SCALE
            expected=wf.geometry_point(x,y,WAVE_Z,roll,f.energy,f.beat,mode)
            np.testing.assert_allclose(particles.birth[0],expected,atol=2e-6)
            if mode in (1,2):
                self.assertLess(np.dot(particles.birth[0,:2],particles.velocity[0,:2]),0)
            if mode==5:
                self.assertGreater(particles.velocity[0,2],0)
            particles.update(.5,.5,WAVE_Z,f,1.3,[],roll+1.5,mode)
            np.testing.assert_allclose(particles.birth[0],expected,atol=2e-6)

    def test_toggle_reprojects_history_without_resetting_it(self):
        try:
            ctx=gl.create_standalone_context(require=330,backend="egl")
        except Exception as exc:
            self.skipTest(f"No headless EGL context: {exc}")
        try:
            r=Renderer(ctx,540)
            target=ctx.simple_framebuffer((960,540))
            for i in range(75):
                t=i/STAMP_HZ
                f=demo_features(t,max(0,t-1/STAMP_HZ))
                r.advance_history(t,f)
            r.render((960,540),t,0,f,target)
            flat=target.read()
            rows,rolls=r.history.rows.copy(),r.history.rolls.copy()
            clock=(r.history.head,r.history.count,r.history.tick,r.history.current_roll)
            r.particles_enabled=False
            r.render((960,540),t,0,f,target)
            flat=target.read()
            seen={flat}
            for geometry in wf.GEOMETRIES[1:]:
                r.geometry=geometry
                r.render((960,540),t,0,f,target)
                pixels=target.read()
                self.assertNotIn(pixels,seen)
                seen.add(pixels)
                np.testing.assert_array_equal(r.history.rows,rows)
                np.testing.assert_array_equal(r.history.rolls,rolls)
                self.assertEqual(clock,(r.history.head,r.history.count,r.history.tick,r.history.current_roll))
            r.geometry="flat"
            r.render((960,540),t,0,f,target)
            self.assertEqual(flat,target.read())
            self.assertEqual(ctx.error,"GL_NO_ERROR")
            target.release()
        finally:
            ctx.release()


class RenderTests(unittest.TestCase):
    def test_visible_particle_layer(self):
        try:
            ctx = gl.create_standalone_context(require=330, backend="egl")
        except Exception as exc:
            self.skipTest(f"No headless EGL context: {exc}")
        try:
            r = Renderer(ctx, 1080)
            size = (1280, 720)
            tex = ctx.texture(size, 4)
            target = ctx.framebuffer([tex])
            f = SpectrumPulseTests.features()
            r.particles_enabled = False
            r.advance_history(0,SpectrumPulseTests.features(SPECTRUM_LANES//2))
            r.advance_history(IMPACT_TRAVEL_TIME,f)
            self.assertEqual(np.count_nonzero(r.particles.life>0),1)
            # Allow the mote to drift away from the bright waveform core.
            t = IMPACT_TRAVEL_TIME+.6
            r.render(size,t,.6,f,target)
            without = np.frombuffer(target.read(components=3, alignment=1), np.uint8).astype(int)
            r.particles_enabled = True
            r.render(size,t,0,f,target)
            with_particles = np.frombuffer(target.read(components=3, alignment=1), np.uint8).astype(int)
            difference = (with_particles - without)
            self.assertGreater(difference.max(), 70)
            self.assertGreater((difference > 18).sum(), 50)
            self.assertEqual(ctx.error, "GL_NO_ERROR")
            target.release()
            tex.release()
        finally:
            ctx.release()

    def test_grid_ripple_visible_and_independently_toggleable(self):
        try:
            ctx = gl.create_standalone_context(require=330, backend="egl")
        except Exception as exc:
            self.skipTest(f"No headless EGL context: {exc}")
        try:
            r = Renderer(ctx,720)
            r.particles_enabled = False
            r.afterglow_enabled = False
            r.electric_enabled = False
            size = (1280,720)
            target = ctx.simple_framebuffer(size)
            # A single center-lane threshold crossing, then silence.
            active = SpectrumPulseTests.features(SPECTRUM_LANES//2)
            quiet = SpectrumPulseTests.features()
            r.advance_history(0,active)
            def frame(t, enabled):
                r.ripple_enabled = enabled
                r.render(size,t,0,quiet,target)
                return np.frombuffer(target.read(components=3,alignment=1),np.uint8).astype(int)
            ys = []
            for t in (.25, .45, .65):
                illuminated = frame(t, True)
                normal = frame(t, False)
                diff = (illuminated-normal).reshape(size[1],size[0],3)
                self.assertGreater(diff.max(),150)
                self.assertGreater((diff>60).sum(),35)
                # Neither the other longitudinal wires nor the historical
                # landscape should light up on a center-frequency crossing.
                self.assertEqual(np.abs(diff[:,:size[0]//2-20]).max(),0)
                self.assertEqual(np.abs(diff[:,size[0]//2+20:]).max(),0)
                self.assertEqual(np.abs(diff[400:]).max(),0)
                weights = np.maximum(diff,0).sum(axis=(1,2))
                ys.append(np.average(np.arange(size[1]), weights=weights))
            self.assertGreater(ys[1],ys[0]+10)
            self.assertGreater(ys[2],ys[1]+10)
            self.assertEqual(np.abs(frame(RIPPLE_LIFETIME+.01,True)-frame(RIPPLE_LIFETIME+.01,False)).max(),0)
            self.assertEqual(ctx.error,"GL_NO_ERROR")
            target.release()
        finally:
            ctx.release()

    def test_palette_anchors_are_shifted_up_in_the_shared_shader(self):
        try:
            ctx = gl.create_standalone_context(require=330, backend="egl")
        except Exception as exc:
            self.skipTest(f"No headless EGL context: {exc}")
        try:
            target = ctx.simple_framebuffer((1,1))
            target.use()
            lanes = np.arange(-1,22,dtype="f4")
            program = ctx.program(vertex_shader="#version 330\nin float lane; out vec3 hue;\n"
                                  + PALETTE_GLSL + "\nvoid main(){hue=spectrum_color(lane);gl_Position=vec4(0,0,0,1);}",
                                  varyings=["hue"])
            buf = ctx.buffer(lanes.tobytes())
            out = ctx.buffer(reserve=len(lanes)*3*4)
            vao = ctx.vertex_array(program,[(buf,"1f","lane")])
            vao.transform(out,mode=gl.POINTS,vertices=len(lanes))
            actual = np.frombuffer(out.read(),dtype="f4").reshape(-1,3)
            expected = np.column_stack([np.interp(lanes,SPECTRUM_COLOR_STOPS,
                                                   SPECTRUM_COLORS[:,i]) for i in range(3)])
            np.testing.assert_allclose(actual,expected,atol=2e-6)
            # Previously these anchors were spread evenly (0,5,10,15,20).
            # All intermediate colors now peak higher in the spectrum.
            self.assertEqual(SPECTRUM_COLOR_STOPS,(4,9,14,18,20))
            np.testing.assert_allclose(actual[1:6],np.tile(SPECTRUM_COLORS[0],(5,1)),atol=2e-6)
            self.assertEqual(ctx.error,"GL_NO_ERROR")
        finally:
            ctx.release()

    def test_frequency_color_is_consistent_in_all_four_rendered_effects(self):
        try:
            ctx = gl.create_standalone_context(require=330, backend="egl")
        except Exception as exc:
            self.skipTest(f"No headless EGL context: {exc}")
        try:
            size = (1280,720)
            target = ctx.simple_framebuffer(size)
            for lane in (3,17):
                r = Renderer(ctx,720,twist_enabled=False)
                r.particles_enabled = False
                r.advance_history(0,SpectrumPulseTests.features(lane))
                f = SpectrumPulseTests.features()
                def frame(t):
                    r.render(size,t,0,f,target)
                    return np.frombuffer(target.read(components=3,alignment=1),np.uint8).astype(int).reshape(-1,3)
                def color_difference(on,off,stage):
                    diff = np.maximum(on-off,0)
                    rgb = diff.sum(axis=0)
                    # Low lanes are distinctly warmer and high lanes cooler.
                    self.assertGreater(diff.max(),20,stage)
                    if lane==3:
                        self.assertGreater(rgb[0],rgb[2]*1.10,(stage,lane,rgb))
                    else:
                        self.assertGreater(rgb[2],rgb[0]*1.10,(stage,lane,rgb))
                # Incoming pulse, before contact; isolate with R.
                t = .50
                r.ripple_enabled = False
                off = frame(t)
                r.ripple_enabled = True
                on = frame(t)
                color_difference(on,off,"incoming spark")
                # Register the exact impact with the renderer before
                # comparing burst on/off to leave the afterglow/mote intact.
                r.advance_history(IMPACT_TRAVEL_TIME,f)
                t = IMPACT_TRAVEL_TIME+.07
                r.impacts_enabled = False
                off = frame(t)
                r.impacts_enabled = True
                on = frame(t)
                color_difference(on,off,"impact")
                t = IMPACT_TRAVEL_TIME+1.0
                r.afterglow_enabled = False
                off = frame(t)
                r.afterglow_enabled = True
                on = frame(t)
                color_difference(on,off,"afterglow")
                # The same already-born mote still carries its lane color.
                r.particles_enabled = False
                off = frame(t)
                r.particles_enabled = True
                on = frame(t)
                color_difference(on,off,"mote")
                self.assertEqual(ctx.error,"GL_NO_ERROR")
            target.release()
        finally:
            ctx.release()

    def test_afterglow_visible_on_historical_wire_only_then_fades(self):
        try:
            ctx = gl.create_standalone_context(require=330, backend="egl")
        except Exception as exc:
            self.skipTest(f"No headless EGL context: {exc}")
        try:
            r = Renderer(ctx,720)
            r.particles_enabled = False
            size = (1280,720)
            target = ctx.simple_framebuffer(size)
            lane = SPECTRUM_LANES//2
            r.advance_history(0,SpectrumPulseTests.features(lane))
            f = SpectrumPulseTests.features()
            def frame(t,enabled):
                r.afterglow_enabled = enabled
                r.render(size,t,0,f,target)
                return np.frombuffer(target.read(components=3,alignment=1),np.uint8).astype(int).reshape(size[1],size[0],3)
            before = IMPACT_TRAVEL_TIME-.05
            np.testing.assert_array_equal(frame(before,True),frame(before,False))
            r.advance_history(IMPACT_TRAVEL_TIME,f)
            self.assertEqual(len(r.afterglow.events),1)
            # At both times the incoming pulse and burst have expired.
            eye = np.array([0,4.7,16.4])
            forward = np.array([0,.9,0])-eye
            forward /= np.linalg.norm(forward)
            right = np.cross(forward,[0,1,0]); right /= np.linalg.norm(right)
            up = np.cross(right,forward)
            rel = np.array([0,0,WAVE_Z])-eye
            seam_y = int((1+np.dot(rel,up)*2.32/np.dot(rel,forward))*size[1]/2)
            ys = []
            intensity = []
            for age in (1.0,2.0):
                t = IMPACT_TRAVEL_TIME+age
                off = frame(t,False)
                on = frame(t,True)
                diff = np.maximum(on-off,0)
                self.assertGreater(diff.max(),20)
                self.assertGreater((diff>10).sum(),35)
                # The center lane only, not neighboring lanes or the foreground.
                self.assertEqual(diff[:,:size[0]//2-20].max(),0)
                self.assertEqual(diff[:,size[0]//2+20:].max(),0)
                self.assertEqual(diff[:seam_y-1].max(),0)
                weights = diff.sum(axis=(1,2))
                ys.append(np.average(np.arange(size[1]),weights=weights))
                intensity.append(diff.max())
            self.assertGreater(ys[1],ys[0]+5)
            self.assertLess(intensity[1],intensity[0])
            t = IMPACT_TRAVEL_TIME+AFTERGLOW_LIFETIME+.01
            np.testing.assert_array_equal(frame(t,True),frame(t,False))
            self.assertEqual(ctx.error,"GL_NO_ERROR")
            target.release()
        finally:
            ctx.release()

    def test_collision_motes_emit_once_at_live_seam_and_not_before(self):
        try:
            ctx = gl.create_standalone_context(require=330, backend="egl")
        except Exception as exc:
            self.skipTest(f"No headless EGL context: {exc}")
        try:
            r = Renderer(ctx,720)
            r.gain = 1.4
            r.advance_history(0,SpectrumPulseTests.features(7))
            f = SpectrumPulseTests.features()
            f.wave = np.sin(np.linspace(0,6*np.pi,WAVE_POINTS)).astype("f4")
            r.advance_history(IMPACT_TRAVEL_TIME-.001,f)
            self.assertFalse(np.any(r.particles.life>0))
            r.advance_history(IMPACT_TRAVEL_TIME,f)
            self.assertEqual(np.count_nonzero(r.particles.life>0),1)
            self.assertEqual(len(r.afterglow.events),1)
            x = SPECTRUM_FIRST_LANE+7
            y = np.interp(x,np.linspace(-12,12,WAVE_POINTS),stamped_wave(f.wave,r.gain))*HEIGHT_SCALE
            np.testing.assert_allclose(r.particles.birth[0],[x,y,WAVE_Z],atol=1e-5)
            r.advance_history(IMPACT_TRAVEL_TIME,f)
            r.advance_history(IMPACT_TRAVEL_TIME+.05,f)
            self.assertEqual(np.count_nonzero(r.particles.life>0),1)
            self.assertGreater(r.particles.pos[0,1],y)
            r.advance_history(2,SpectrumPulseTests.features(12))
            r.ripple_enabled = False
            r.advance_history(2+IMPACT_TRAVEL_TIME,f)
            self.assertEqual(np.count_nonzero(r.particles.life>0),1)
            self.assertEqual([lane for _,lane,_ in r.afterglow.events],[7])
            # Re-enable after a hidden collision: do not emit it late.
            r.ripple_enabled = True
            r.advance_history(2+IMPACT_TRAVEL_TIME+.05,f)
            self.assertEqual(np.count_nonzero(r.particles.life>0),1)
        finally:
            ctx.release()

    def test_arrival_burst_is_local_visible_and_follows_live_wave(self):
        try:
            ctx = gl.create_standalone_context(require=330, backend="egl")
        except Exception as exc:
            self.skipTest(f"No headless EGL context: {exc}")
        try:
            r = Renderer(ctx,1080)
            r.particles_enabled = False
            size = (1920,1080)
            target = ctx.simple_framebuffer(size)
            lane = SPECTRUM_LANES//2
            active = SpectrumPulseTests.features(lane)
            r.advance_history(0,active)
            t = IMPACT_TRAVEL_TIME+.055
            f = SpectrumPulseTests.features()
            f.wave[:] = .40
            f.raw_wave = f.wave.copy()
            r.gain = 1.2
            def frame(time, enabled, electric=True):
                r.impacts_enabled = enabled
                r.electric_enabled = electric
                r.render(size,time,0,f,target)
                return np.frombuffer(target.read(components=3,alignment=1),np.uint8).astype(int).reshape(size[1],size[0],3)
            normal = frame(t,False)
            with_burst = frame(t,True)
            diff = np.maximum(with_burst-normal,0)
            self.assertGreater(diff.max(),100)
            self.assertGreater((diff>30).sum(),80)
            # Anchor to the actual current waveform projection, not a
            # static screen y-position. This duplicates the camera math.
            eye = np.array([0,4.7,16.4])
            forward = np.array([0,.9,0])-eye
            forward /= np.linalg.norm(forward)
            right = np.cross(forward,[0,1,0]); right /= np.linalg.norm(right)
            up = np.cross(right,forward)
            rel = np.array([0,.4*r.gain*HEIGHT_SCALE,WAVE_Z])-eye
            depth = np.dot(rel,forward)
            expected_x = size[0]/2
            expected_y = (1+np.dot(rel,up)*2.32/depth)*size[1]/2
            yy, xx = np.where(diff.max(axis=2)>12)
            self.assertLess(np.abs(xx-expected_x).max(),56)
            self.assertLess(np.abs(yy-expected_y).max(),56)
            self.assertGreater(max(np.abs(xx-expected_x).max(),np.abs(yy-expected_y).max()),23)
            no_sizzle = frame(t,True,False)
            self.assertGreater(np.maximum(with_burst-no_sizzle,0).max(),45)
            r.ripple_enabled = False
            np.testing.assert_array_equal(frame(t,True),frame(t,False))
            r.ripple_enabled = True
            end = IMPACT_TRAVEL_TIME+IMPACT_DURATION+.01
            np.testing.assert_array_equal(frame(end,True),frame(end,False))
            self.assertEqual(ctx.error,"GL_NO_ERROR")
            target.release()
        finally:
            ctx.release()

    def test_electric_corona(self):
        try:
            ctx = gl.create_standalone_context(require=330, backend="egl")
        except Exception as exc:
            self.skipTest(f"No headless EGL context: {exc}")
        try:
            r = Renderer(ctx, 1080)
            size = (1280, 720)
            tex = ctx.texture(size, 4)
            target = ctx.framebuffer([tex])
            r.particles_enabled = False

            def frame(t, f, enabled):
                r.electric_enabled = enabled
                r.render(size, t, 0, f, target)
                return np.frombuffer(target.read(components=3, alignment=1), np.uint8).astype(int)

            f = demo_features(3.6, 3.6)
            difference = frame(3.6, f, True) - frame(3.6, f, False)
            self.assertGreater(difference.max(), 15)
            self.assertGreater((difference > 1).sum(), 30)

            # Explicitly remove all unfiltered detail: the corona must disappear
            # even with significant audio energy.
            no_detail = Features(f.wave, f.energy, f.beat, f.beat_age, f.onset, f.rms, f.wave.copy())
            np.testing.assert_array_equal(frame(4.0, no_detail, False), frame(4.0, no_detail, True))
            quiet = Features(np.zeros(WAVE_POINTS, dtype="f4"), 0, 0, 10, False, 0)
            np.testing.assert_array_equal(frame(20., quiet, False),
                                          frame(20., quiet, True))
            self.assertEqual(ctx.error, "GL_NO_ERROR")
            target.release()
            tex.release()
        finally:
            ctx.release()

    def test_gpu_stamp_moves_with_grid(self):
        try:
            ctx = gl.create_standalone_context(require=330, backend="egl")
        except Exception as exc:
            self.skipTest(f"No headless EGL context: {exc}")
        try:
            r = Renderer(ctx, 720)
            target = ctx.simple_framebuffer((1, 1))
            target.use()
            profile = np.linspace(-1, 1, WAVE_POINTS, dtype="f4")
            f = Features(profile, 0.55, 0.8, 0, True, 0.1)
            quiet = Features(np.zeros(WAVE_POINTS, dtype="f4"), 0, 0, 10, False, 0)
            program = ctx.program(vertex_shader="#version 330\n"
                "in vec2 in_xz; out vec3 sample_value;\n" + FIELD +
                "void main() { sample_value = field_stamp(in_xz.x, in_xz.y); }",
                varyings=["sample_value"])
            x = [-6.0, 6.0]
            r.advance_history(0, f)

            def sample(points):
                r.wave_tex.use(0)
                r.history_tex.use(1)
                uniforms = dict(wave_tex=0, history_tex=1,
                    wave_z=WAVE_Z, approach_width=APPROACH_WIDTH, scroll_speed=SCROLL_SPEED, sample_hz=float(STAMP_HZ),
                    history_rows=STAMP_ROWS, history_head=r.history.head,
                    history_count=r.history.count, history_fraction=r.history.fraction)
                for name, v in uniforms.items():
                    program[name].value = v
                buf = ctx.buffer(np.asarray(points, dtype="f4").tobytes())
                out = ctx.buffer(reserve=len(points)*12)
                vao = ctx.vertex_array(program, [(buf, "2f", "in_xz")])
                vao.transform(out, mode=gl.POINTS, vertices=len(points))
                values = np.frombuffer(out.read(), dtype="f4").reshape(-1,3)
                vao.release()
                buf.release()
                out.release()
                return values

            original = sample([(v, WAVE_Z) for v in x])
            np.testing.assert_allclose(original, [[-0.5, 0.55, 0.8],
                                                    [0.5, 0.55, 0.8]], atol=1e-5)
            np.testing.assert_allclose(sample([(v, WAVE_Z+APPROACH_WIDTH+0.1) for v in x]), 0, atol=1e-5)
            np.testing.assert_allclose(sample([(v, WAVE_Z+APPROACH_WIDTH/2) for v in x]), original * 0.5, atol=1e-5)
            for i in range(1, 121):
                t = i / STAMP_HZ
                r.advance_history(t, quiet)
                if i in (30, 90, 120):
                    # The same exact signed heights and colors must follow the
                    # scrolling grid, even as the current waveform goes flat.
                    old_z = WAVE_Z - SCROLL_SPEED * t
                    np.testing.assert_allclose(sample([(v, old_z) for v in x]), original, atol=1e-4)
                    np.testing.assert_allclose(sample([(v, WAVE_Z) for v in x]), 0, atol=1e-5)
            self.assertEqual(ctx.error, "GL_NO_ERROR")
            program.release()
            target.release()
        finally:
            ctx.release()

    def test_distant_mesh_row_keeps_shape_across_history_wrap(self):
        try:
            ctx = gl.create_standalone_context(require=330, backend="egl")
        except Exception as exc:
            self.skipTest(f"No headless EGL context: {exc}")
        try:
            r = Renderer(ctx, 720)
            target = ctx.simple_framebuffer((1, 1))
            target.use()
            x = np.array([-6., 0., 6.], dtype="f4")
            p = np.linspace(-0.7, 0.7, WAVE_POINTS, dtype="f4")
            saved = Features(p, 0.38, 0.72, 0, True, 0.1)
            # Neighboring stamps intentionally alternate, so any fixed-grid
            # resampling or ring alias would be obvious in this test.
            def f(i):
                if i == 140:
                    return saved
                if i == 110:
                    return Features(p, .82, 1., 0., True, .28)
                return Features(np.full(WAVE_POINTS, (-1)**i*0.8, dtype="f4"),
                                0.36, 0.3, 0, False, 0.1)
            for i in range(511):
                r.advance_history(i / STAMP_HZ, f(i))
            program = ctx.program(vertex_shader=GRID_VS, varyings=["world", "stamp"])
            original = np.column_stack((np.array([-0.35, 0., 0.35]),
                                        np.full(3, 0.38), np.full(3, 0.72)))
            previous_z = None
            self.assertEqual(r.orientation.spin_count, 1)
            self.assertAlmostEqual(abs(r.orientation.turn_offset), 2*np.pi)
            saved_roll = float(r.history.rolls[140])
            self.assertGreater(abs(saved_roll), 0.05)
            rotated = np.array([wf.rotate_cross_section(float(xi), float(yi)*HEIGHT_SCALE, saved_roll)
                                for xi, yi in zip(x, original[:,0])])
            for tick in (510.25, 510.9, 511.2, 511.9, 512.05, 513.0, 513.75):
                t = tick / STAMP_HZ
                r.advance_history(t, f(round(tick)))
                age = r.history.tick - 140
                self.assertLess(age, VISIBLE_HISTORY_ROWS)
                r.wave_tex.use(0)
                r.history_tex.use(1)
                values = dict(aspect=16/9, wave_tex=0, history_tex=1,
                    wave_z=WAVE_Z, height_scale=HEIGHT_SCALE, approach_width=APPROACH_WIDTH,
                    scroll_speed=SCROLL_SPEED, sample_hz=float(STAMP_HZ),
                    history_rows=STAMP_ROWS, history_head=r.history.head,
                    history_count=r.history.count, history_fraction=r.history.fraction)
                for name, v in values.items():
                    if name in program:
                        program[name].value = v
                encoded = WAVE_Z - (age+1)*STAMP_SPACING
                buf = ctx.buffer(np.column_stack((x, np.full(3, encoded))).astype("f4").tobytes())
                out = ctx.buffer(reserve=len(x)*24)
                vao = ctx.vertex_array(program, [(buf, "2f", "in_xz")])
                vao.transform(out, mode=gl.POINTS, vertices=len(x))
                data = np.frombuffer(out.read(), dtype="f4").reshape(-1, 6)
                predicted_z = WAVE_Z - (tick-140)*STAMP_SPACING
                np.testing.assert_allclose(data[:,3:], original, atol=1e-5)
                np.testing.assert_allclose(data[:,:2], rotated, atol=1e-5)
                self.assertEqual(float(r.history.rolls[140]), saved_roll)
                self.assertGreater(abs(r.history.current_roll - saved_roll), 0.03)
                np.testing.assert_allclose(data[:,2], predicted_z, atol=1e-5)
                if previous_z is not None:
                    self.assertLess(data[0,2], previous_z)
                previous_z = data[0,2]
                vao.release()
                out.release()
                buf.release()
            self.assertEqual(ctx.error, "GL_NO_ERROR")
            program.release()
            target.release()
        finally:
            ctx.release()

    def test_waveform_center_matches_grid_surface(self):
        try:
            ctx = gl.create_standalone_context(require=330, backend="egl")
        except Exception as exc:
            self.skipTest(f"No headless EGL context: {exc}")
        try:
            r = Renderer(ctx, 720)
            target = ctx.simple_framebuffer((1, 1))
            target.use()
            # Include both peaks and troughs. Test the actual two vertex
            # shaders, not just the CPU history, for matching screen positions.
            profile = np.sin(np.linspace(0, 6*np.pi, WAVE_POINTS, dtype="f4"))
            for i in range(31):
                spec = np.zeros(SPECTRUM_LANES,dtype="f4")
                if i >= 2:
                    spec[0] = .2
                f = Features(profile, 0.7, 0.9, 0, i == 2, 0.1, spectrum=spec)
                r.advance_history(i/STAMP_HZ, f)
            self.assertGreater(abs(r.history.current_roll), 0.1)
            r.wave_tex.use(0)
            r.history_tex.use(1)
            xs = np.linspace(-10, 10, 41, dtype="f4")
            uniforms = dict(aspect=16/9, raster=(1280,720), wave_tex=0,
                            history_tex=1, wave_z=WAVE_Z,
                            height_scale=HEIGHT_SCALE, approach_width=APPROACH_WIDTH,
                            live_roll=r.history.current_roll, near_z=NEAR_Z,
                            front_roll_delta=r.orientation.front_delta,
                            spectrum_first_lane=SPECTRUM_FIRST_LANE,
                            scroll_speed=SCROLL_SPEED, sample_hz=float(STAMP_HZ),
                            history_rows=STAMP_ROWS, history_head=r.history.head,
                            history_count=r.history.count, history_fraction=r.history.fraction,
                            energy=f.energy, beat=f.beat)

            def positions(shader, attribute, values):
                program = ctx.program(vertex_shader=shader, varyings=["gl_Position"])
                for k, v in uniforms.items():
                    if k in program:
                        program[k].value = v
                buf = ctx.buffer(np.asarray(values, dtype="f4").tobytes())
                out = ctx.buffer(reserve=len(xs)*16)
                vao = ctx.vertex_array(program, [(buf, f"{values.shape[1]}f", attribute)])
                vao.transform(out, mode=gl.POINTS, vertices=len(xs))
                clip = np.frombuffer(out.read(), dtype="f4").reshape(-1,4)
                vao.release()
                out.release()
                buf.release()
                program.release()
                return clip

            uniforms.update(cylinder_radius=wf.CYLINDER_RADIUS,cylinder_relief=wf.CYLINDER_RELIEF,
                            cylinder_height_response=wf.CYLINDER_HEIGHT_RESPONSE,
                            cylinder_lane_scale=wf.CYLINDER_LANE_SCALE)
            lane_xs=xs.copy()
            for mode in range(len(wf.GEOMETRIES)):
                uniforms["geometry_mode"]=float(mode)
                xs=lane_xs*wf.CYLINDER_LANE_SCALE if wf.closed_geometry(mode) else lane_xs
                for angle in (r.history.current_roll, np.pi/2, np.pi, 2*np.pi+.34):
                    uniforms["live_roll"] = angle
                    grid = positions(GRID_VS, "in_xz", np.column_stack((xs, np.full_like(xs, WAVE_Z))))
                    trace = positions(WAVE_VS, "in_x_side", np.column_stack((xs, np.zeros_like(xs))))
                    np.testing.assert_allclose(grid[:, [0,1,3]], trace[:, [0,1,3]], atol=1e-5)
                    np.testing.assert_allclose(trace[:,2], grid[:,2] - 0.00016*grid[:,3], atol=3e-6)
                    impact = positions(wf.IMPACT_VS, "in_impact",
                                       np.column_stack((lane_xs, np.zeros_like(xs), np.ones_like(xs), np.zeros_like(xs))))
                    np.testing.assert_allclose(grid[:, [0,1,3]], impact[:, [0,1,3]], atol=1e-5)
                    np.testing.assert_allclose(impact[:,2], grid[:,2] - 0.00024*grid[:,3], atol=3e-6)
                if wf.closed_geometry(mode):
                    # Exact closure in all closed geometries.
                    xs=np.array([-12.,12.],dtype="f4")
                    grid=positions(GRID_VS,"in_xz",np.column_stack((xs,np.full_like(xs,WAVE_Z))))
                    np.testing.assert_allclose(grid[0],grid[1],atol=1e-5)
            self.assertEqual(ctx.error, "GL_NO_ERROR")
            target.release()
        finally:
            ctx.release()

    def test_landscape_persists_after_wave_goes_flat(self):
        try:
            ctx = gl.create_standalone_context(require=330, backend="egl")
        except Exception as exc:
            self.skipTest(f"No headless EGL context: {exc}")
        try:
            r = Renderer(ctx, 720)
            r.particles_enabled = False
            r.electric_enabled = False
            size = (1280, 720)
            target = ctx.simple_framebuffer(size)
            quiet = Features(np.zeros(WAVE_POINTS, dtype="f4"), 0, 0, 10, False, 0)
            for i in range(120):
                t = i / STAMP_HZ
                r.advance_history(t, demo_features(t, t-1/STAMP_HZ))
            for i in range(120, 151):
                r.advance_history(i / STAMP_HZ, quiet)
            r.render(size, 5.0, 0, quiet, target)
            wake = np.frombuffer(target.read(components=3, alignment=1), np.uint8).astype(int)
            r.history = WaveHistory()
            r.render(size, 5.0, 0, quiet, target)
            flat = np.frombuffer(target.read(components=3, alignment=1), np.uint8).astype(int)
            diff = np.abs(wake-flat).reshape(size[1], size[0],3)
            self.assertGreater((diff[350:] > 15).sum(), 1000)
            self.assertEqual(ctx.error, "GL_NO_ERROR")
            target.release()
        finally:
            ctx.release()

    def test_resize_and_upscale(self):
        try:
            ctx = gl.create_standalone_context(require=330, backend="egl")
        except Exception as exc:
            self.skipTest(f"No headless EGL context: {exc}")
        try:
            renderer = Renderer(ctx, 1080)
            for size in [(1280, 720), (3840, 2160), (1920, 1080), (1024, 768)]:
                tex = ctx.texture(size, 4)
                target = ctx.framebuffer([tex])
                try:
                    renderer.render(size, 3.6, 1/30, demo_features(3.6, 3.4), target)
                    self.assertLessEqual(renderer.size[0], 1920)
                    self.assertLessEqual(renderer.size[1], 1080)
                    self.assertLessEqual(renderer.size[0], size[0])
                    self.assertLessEqual(renderer.size[1], size[1])
                    pixels = np.frombuffer(target.read(components=3, alignment=1), np.uint8)
                    self.assertGreater(pixels.max(), 100)
                    self.assertEqual(ctx.error, "GL_NO_ERROR")
                finally:
                    target.release()
                    tex.release()
        finally:
            ctx.release()


if __name__ == "__main__":
    unittest.main()
