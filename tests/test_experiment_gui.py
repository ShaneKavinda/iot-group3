"""Setup regression tests and opt-in desktop checks; no broker/Pico is started.

Run with IOT_GUI_TESTS=1 in a desktop session with Tk available.
"""
import importlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

try:
    import tkinter as tk
except ModuleNotFoundError:  # Host Python without Tk bindings.
    tk = None

ROOT = Path(__file__).resolve().parents[1]

if tk is None:
    raise unittest.SkipTest('Tkinter is not available on this Python build')


class ReplaySetupTests(unittest.TestCase):
    """Exercise GUI setup validation without creating desktop windows."""

    def setUp(self):
        with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
            self.module = importlib.import_module('experiment_gui')
            schedules = importlib.import_module('generate_schedule')
        (ROOT / 'data').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / 'data')
        self.addCleanup(self.temp.cleanup)
        output = Path(self.temp.name)
        client = output / 'client.json'
        client.write_text('{}')
        self.schedule = output / 'pilot_01.json'
        schedules.save(schedules.generate(101, 600), self.schedule)
        self.app = self.module.ExperimentApp.__new__(self.module.ExperimentApp)
        values = dict(capture_enabled=False, port='COM8', broker_exe=sys.executable,
                      broker_config=str(output / 'unused.conf'), client_config=str(client),
                      duration='600', on_c='22.5', off_c='22.0', manage_broker=False,
                      deploy=False, workload_mode='real-demo', seed='31', episodes='15',
                      schedule_file=str(self.schedule))
        values.update(defense_mode='B0', padding_target='320')
        for name, value in values.items():
            setattr(self.app, name, Mock(get=Mock(return_value=value)))
        self.app.worker = None
        self.app.root = Mock()

    def test_replay_in_real_demo_shows_error_without_starting_hardware(self):
        with patch.object(self.module.messagebox, 'showerror') as error, \
                patch.object(self.module, 'ExperimentController') as controller:
            self.app.start()
        error.assert_called_once()
        self.assertIn('Select scheduled workload mode', error.call_args.args[1])
        controller.assert_not_called()
        self.assertIsNone(self.app.worker)

    def test_scheduled_replay_preserves_the_selected_schedule(self):
        self.app.workload_mode.get.return_value = 'scheduled'
        settings = self.app.settings()
        self.assertEqual(settings.schedule_file, self.schedule.resolve())
        self.assertEqual(settings.schedule_document()['seed'], 101)
        self.assertEqual(settings.schedule_document()['total_ms'], 620000)

    def test_d1_selection_reaches_validated_settings(self):
        self.app.workload_mode.get.return_value = 'scheduled'
        self.app.defense_mode.get.return_value = 'D1'
        settings = self.app.settings()
        self.assertEqual(settings.defense_mode, 'D1')
        self.assertEqual(settings.padding_target_bytes, 320)
        self.app.padding_target.get.return_value = '0'
        with self.assertRaisesRegex(ValueError, 'positive integer'):
            self.app.settings()


@unittest.skipUnless(os.environ.get('IOT_GUI_TESTS') == '1', 'opt-in Tk desktop checks')
class ExperimentGuiTests(unittest.TestCase):
    def setUp(self):
        with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
            self.module = importlib.import_module('experiment_gui')
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.destroy)
        with patch.object(self.module.list_ports, 'comports', return_value=[]):
            self.app = self.module.ExperimentApp(self.root)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name)

    def destroy(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def test_run_controls_and_live_log_progress(self):
        controller = Mock(output=self.output, finished=False)
        self.app.controller = controller
        self.app.set_running(True)
        self.assertEqual(str(self.app.start_button.cget('state')), 'disabled')
        self.assertEqual(str(self.app.stop_button.cget('state')), 'normal')
        (self.output / 'device.log').write_text('elapsed_s=0.01 valid=true\nelapsed_s=12.01 valid=true\n')
        (self.output / 'broker.log').write_text('broker fixture output\n')
        self.app.events.put(('output', str(self.output)))
        self.app.events.put(('running', 'Capture running'))
        self.app.poll()
        self.assertEqual(float(self.app.progress.cget('value')), 12)
        self.assertIn('elapsed_s=12.01', self.app.panes['Device'].get('1.0', 'end'))
        self.assertIn('broker fixture output', self.app.panes['Broker'].get('1.0', 'end'))
        self.assertEqual(self.app.folder_text.get(), str(self.output))
        controller.finished = True
        self.app.events.put(('done', ''))
        self.app.poll()
        self.assertEqual(str(self.app.start_button.cget('state')), 'normal')
        self.assertEqual(str(self.app.observation_button.cget('state')), 'normal')

    def test_start_dispatches_to_worker_and_resets_led_confirmations(self):
        controller = Mock(output=self.output, finished=False)
        self.app.settings = Mock(return_value=self.module.ExperimentSettings())
        self.app.led_on.set(True)
        self.app.led_off.set(True)
        with patch.object(self.module, 'ExperimentController', return_value=controller):
            self.app.start()
        self.app.worker.join(timeout=3)
        self.assertFalse(self.app.worker.is_alive())
        controller.run.assert_called_once()
        self.assertFalse(self.app.led_on.get())
        self.assertFalse(self.app.led_off.get())
        self.app.poll()
        self.assertEqual(str(self.app.start_button.cget('state')), 'normal')

    def test_close_requests_cleanup_and_waits_for_done(self):
        controller = Mock(output=None, finished=False)
        self.app.controller = controller
        self.app.worker = Mock()
        self.app.worker.is_alive.return_value = True
        self.app.close()
        controller.stop.assert_called_once()
        self.assertTrue(self.root.winfo_exists())
        self.assertTrue(self.app.closing)
        self.app.events.put(('done', ''))
        self.app.poll()
        with self.assertRaises(tk.TclError):
            self.root.winfo_exists()

    def test_scheduled_controls_validate_and_disable_real_demo_observation(self):
        client = self.output / 'client.json'
        client.write_text('{}')
        self.app.client_config.set(str(client))
        self.app.manage_broker.set(False)
        self.app.workload_mode.set('scheduled')
        self.app.duration.set('600')
        self.app.seed.set('99')
        self.app.episodes.set('15')
        settings = self.app.settings()
        self.assertEqual(settings.schedule_document()['seed'], 99)
        self.assertEqual(settings.schedule_document()['total_ms'], 620000)
        self.app.controller = Mock(settings=settings, finished=True, output=self.output)
        self.app.set_running(False)
        self.assertEqual(str(self.app.observation_button.cget('state')), 'disabled')

    def test_capture_controls_use_selected_interface_and_ipv4_endpoints(self):
        client = self.output / 'client.json'
        client.write_text('{"mqtt":{"host":"192.0.2.2","port":8883}}')
        self.app.client_config.set(str(client))
        self.app.manage_broker.set(False)
        self.app.capture_enabled.set(True)
        self.app.capture_interface.set(r'5. \Device\NPF_TEST (Wi-Fi)')
        self.app.capture_pico_ip.set('192.0.2.1')
        self.app.capture_broker_ip.set('192.0.2.2')
        with patch.object(self.module.CaptureConfig, 'validate'):
            settings = self.app.settings()
        self.assertEqual(settings.capture_config.interface, r'\Device\NPF_TEST')
        self.assertEqual(settings.capture_config.pico_ip, '192.0.2.1')
        self.assertEqual(settings.capture_config.broker_port, 8883)

    def test_capture_setup_error_is_shown_before_starting_a_worker(self):
        self.app.settings = Mock(side_effect=self.module.CaptureError('No capture interface'))
        with patch.object(self.module.messagebox, 'showerror') as error:
            self.app.start()
        error.assert_called_once()
        self.assertIsNone(self.app.worker)


if __name__ == '__main__':
    unittest.main()
