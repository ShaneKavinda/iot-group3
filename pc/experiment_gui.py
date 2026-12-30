"""Desktop controls for a provisioned Pico W, Mosquitto and TLS subscriber."""
import os
import json
from pathlib import Path
import queue
import re
import shutil
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from serial.tools import list_ports

from experiment_control import ExperimentController, ExperimentSettings, ROOT
from run_m09 import DEFENSE_MODES
from capture_tools import CaptureConfig, CaptureError, list_interfaces


class ExperimentApp:
    def __init__(self, root, live_demo=False, model_run=None, duration_s=None):
        self.root = root
        self.live_default = live_demo
        self.startup_duration_s = duration_s
        self.model_run = model_run or ROOT / 'data/m21_analysis_v1'
        self.live_models = self.live_preview = None
        self.events = queue.Queue()
        self.controller = None
        self.worker = None
        self.closing = False
        self.offsets = {}
        self.inputs = []
        self.first_elapsed = None
        self.build()
        self.root.protocol('WM_DELETE_WINDOW', self.close)
        self.root.after(200, self.poll)

    def build(self):
        self.root.title('IoT Group 3 | Short live alarm demo' if self.live_default
                        else 'IoT Group 3 | Experiment console')
        self.root.geometry('1050x940')
        self.root.minsize(850, 830)
        frame = ttk.Frame(self.root, padding=16)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='Experiment console', font=('Segoe UI', 20, 'bold')).pack(anchor='w')
        ttk.Label(frame, text='Pico W / BMP280  •  B0 / D1 / D2 / D3 telemetry  •  Verified TLS',
                  padding=(0, 3, 0, 12)).pack(anchor='w')
        setup = ttk.LabelFrame(frame, text='Experiment setup', padding=10)
        setup.pack(fill='x')
        setup.columnconfigure(1, weight=1)
        defaults = ExperimentSettings()
        self.port = tk.StringVar(value=defaults.port)
        self.broker_exe = tk.StringVar(value=shutil.which('mosquitto') or defaults.broker_executable)
        self.broker_config = tk.StringVar(value=str(defaults.broker_config))
        self.client_config = tk.StringVar(value=str(defaults.client_config))
        initial_duration = self.startup_duration_s
        if initial_duration is None:
            initial_duration = 90 if self.live_default else defaults.duration_s
        self.duration = tk.StringVar(value=str(initial_duration))
        self.on_c = tk.StringVar(value=str(defaults.on_c))
        self.off_c = tk.StringVar(value=str(defaults.off_c))
        self.manage_broker = tk.BooleanVar(value=True)
        self.deploy = tk.BooleanVar(value=True)
        self.defense_mode = tk.StringVar(value=defaults.defense_mode)
        self.padding_target = tk.StringVar(value=str(defaults.padding_target_bytes))
        ttk.Label(setup, text='Pico serial port').grid(row=0, column=0, sticky='w', padx=(0, 12))
        self.ports = ttk.Combobox(setup, textvariable=self.port)
        self.ports.grid(row=0, column=1, sticky='ew', pady=3)
        refresh = ttk.Button(setup, text='Refresh', command=self.refresh_ports)
        refresh.grid(row=0, column=2, padx=(8, 0))
        self.inputs.extend([self.ports, refresh])
        self.refresh_ports()
        self.entry(setup, 1, 'Mosquitto executable', self.broker_exe, browse=True)
        self.entry(setup, 2, 'Broker configuration', self.broker_config, browse=True)
        self.entry(setup, 3, 'PC client configuration', self.client_config, browse=True)
        timing = ttk.Frame(setup)
        timing.grid(row=4, column=0, columnspan=3, sticky='ew', pady=8)
        for column, (label, variable) in enumerate((('Duration (s)', self.duration),
                                                   ('Alarm ON (°C)', self.on_c),
                                                   ('Alarm OFF (°C)', self.off_c))):
            ttk.Label(timing, text=label).grid(row=0, column=column * 2, padx=(0, 8))
            entry = ttk.Entry(timing, textvariable=variable, width=9)
            entry.grid(row=0, column=column * 2 + 1, padx=(0, 20))
            self.inputs.append(entry)
        defense = ttk.Frame(setup)
        defense.grid(row=12, column=0, columnspan=3, sticky='w', pady=8)
        ttk.Label(defense, text='Defense').pack(side='left', padx=(0, 8))
        defense_mode = ttk.Combobox(defense, textvariable=self.defense_mode,
                                   values=DEFENSE_MODES, width=8, state='readonly')
        defense_mode.pack(side='left')
        ttk.Label(defense, text='D1/D3 payload target (bytes)').pack(side='left', padx=8)
        target = ttk.Entry(defense, textvariable=self.padding_target, width=9)
        target.pack(side='left')
        self.inputs.extend([defense_mode, target])
        for row, text, variable in ((5, 'Start a local broker (uncheck to use a running broker)',
                                     self.manage_broker),
                                    (6, 'Upload current Pico application sources before the run', self.deploy)):
            checkbox = ttk.Checkbutton(setup, text=text, variable=variable)
            checkbox.grid(row=row, column=0, columnspan=3, sticky='w', pady=2)
            self.inputs.append(checkbox)
        ttk.Label(setup, text='Sampling: 1 s   •   Publication: 5 s   •   M09: use at least 610 s',
                  foreground='#555555').grid(row=7, column=0, columnspan=3, sticky='w', pady=(8, 0))
        self.workload_mode = tk.StringVar(value='real-demo')
        self.seed = tk.StringVar(value='31')
        self.episodes = tk.StringVar(value='15')
        self.schedule_file = tk.StringVar()
        workload = ttk.Frame(setup)
        workload.grid(row=8, column=0, columnspan=3, sticky='w', pady=8)
        ttk.Label(workload, text='Workload').pack(side='left', padx=(0, 8))
        mode = ttk.Combobox(workload, textvariable=self.workload_mode,
                            values=('real-demo', 'scheduled', 'm16-stress', 'm18-integration'), width=18, state='readonly')
        mode.pack(side='left')
        self.inputs.append(mode)
        for label, variable in (('Seed', self.seed), ('Episodes', self.episodes)):
            ttk.Label(workload, text=label).pack(side='left', padx=8)
            entry = ttk.Entry(workload, textvariable=variable, width=9)
            entry.pack(side='left')
            self.inputs.append(entry)
        self.entry(setup, 9, 'Replay schedule (optional)', self.schedule_file, browse=True)
        ttk.Label(setup, text='Scheduled modes add 15 s warm-up and 5 s tail.\n'
                  'M16 stress: D2; M18 integration: B0/D1/D2/D3. Use 420 s, source upload, local broker, capture; replay empty.',
                  foreground='#555555').grid(row=10, column=0, columnspan=3, sticky='w')
        self.capture_enabled = tk.BooleanVar(value=self.live_default)
        capture_checkbox = ttk.Checkbutton(setup, text='Capture Pico/broker packets (M11) — configure Capture setup tab',
                                           variable=self.capture_enabled,
                                           command=lambda: notebook.select(capture_tab) if self.capture_enabled.get() else None)
        capture_checkbox.grid(row=11, column=0, columnspan=3, sticky='w', pady=(6, 0))
        self.inputs.append(capture_checkbox)
        self.live_enabled = tk.BooleanVar(value=self.live_default)
        live_checkbox = ttk.Checkbutton(setup,
            text='Live frozen-model predictions (real-demo + packet capture; 5 s windows)',
            variable=self.live_enabled)
        live_checkbox.grid(row=13, column=0, columnspan=3, sticky='w', pady=3)
        self.inputs.append(live_checkbox)
        actions = ttk.Frame(frame, padding=(0, 10))
        actions.pack(fill='x')
        self.start_button = ttk.Button(actions, text='Start experiment', command=self.start)
        self.start_button.pack(side='left')
        self.stop_button = ttk.Button(actions, text='Stop and restore', command=self.stop, state='disabled')
        self.stop_button.pack(side='left', padx=8)
        self.folder_button = ttk.Button(actions, text='Open log folder', command=self.open_folder,
                                        state='disabled')
        self.folder_button.pack(side='left')
        self.status_text = tk.StringVar(value='Ready. Connect the provisioned Pico and close serial monitors.')
        ttk.Label(frame, textvariable=self.status_text, wraplength=950).pack(anchor='w')
        self.folder_text = tk.StringVar(value='Automatic logs: data/experiments/<UTC date and time>/')
        ttk.Label(frame, textvariable=self.folder_text, wraplength=950,
                  foreground='#555555').pack(anchor='w', pady=5)
        self.progress = ttk.Progressbar(frame, maximum=defaults.duration_s)
        self.progress.pack(fill='x', pady=(0, 8))
        notebook = ttk.Notebook(frame)
        notebook.pack(fill='both', expand=True)
        self.panes = {}
        for name in ('Activity', 'Live predictions', 'Device', 'Subscriber', 'Broker', 'Setup', 'Capture'):
            pane = ScrolledText(notebook, height=8, font=('Consolas', 9), state='disabled', wrap='word')
            notebook.add(pane, text=name)
            self.panes[name] = pane
        capture_tab = ttk.Frame(notebook, padding=12)
        notebook.add(capture_tab, text='Capture setup')
        capture_tab.columnconfigure(1, weight=1)
        self.capture_interface = tk.StringVar()
        self.capture_pico_ip = tk.StringVar()
        self.capture_broker_ip = tk.StringVar()
        self.capture_port = tk.StringVar(value='8883')
        self.wireshark_dir = tk.StringVar()
        try:
            document = json.loads((ROOT / 'pc/config.local.json').read_text(encoding='utf-8-sig'))
            defaults = document.get('capture', {})
            if not isinstance(defaults, dict):
                raise ValueError('Capture configuration must be an object')
            self.capture_interface.set(str(defaults.get('interface') or ''))
            self.capture_pico_ip.set(defaults.get('pico_ip') or '')
            self.capture_broker_ip.set(defaults.get('broker_ip') or document.get('mqtt', {}).get('host', ''))
            self.capture_port.set(str(document.get('mqtt', {}).get('port', 8883)))
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        ttk.Label(capture_tab, text='Network interface').grid(row=0, column=0, sticky='w', padx=(0, 12))
        self.capture_interfaces = ttk.Combobox(capture_tab, textvariable=self.capture_interface)
        self.capture_interfaces.grid(row=0, column=1, sticky='ew')
        refresh_capture = ttk.Button(capture_tab, text='Find interfaces', command=self.refresh_interfaces)
        refresh_capture.grid(row=0, column=2, padx=(8, 0))
        self.inputs.extend([self.capture_interfaces, refresh_capture])
        self.entry(capture_tab, 1, 'Pico IPv4 address', self.capture_pico_ip)
        self.entry(capture_tab, 2, 'Broker IPv4 address', self.capture_broker_ip)
        self.entry(capture_tab, 3, 'Broker TLS port', self.capture_port)
        self.entry(capture_tab, 4, 'Wireshark folder (optional)', self.wireshark_dir)
        ttk.Label(capture_tab, text='Select the interface carrying Pico traffic. Capture starts automatically before boot.\n'
                  'Raw packets and quality reports stay in pcaps/; only approved columns enter metadata_only/.',
                  wraplength=800).grid(row=5, column=0, columnspan=3, sticky='w', pady=10)
        observation = ttk.LabelFrame(frame, text='Physical LED observation — after the run', padding=8)
        observation.pack(fill='x', pady=(10, 0))
        self.observer = tk.StringVar()
        self.led_on = tk.BooleanVar(value=False)
        self.led_off = tk.BooleanVar(value=False)
        ttk.Label(observation, text='Observer').grid(row=0, column=0, padx=(0, 8))
        ttk.Entry(observation, textvariable=self.observer, width=23).grid(row=0, column=1)
        ttk.Checkbutton(observation, text='I saw LED ON', variable=self.led_on).grid(row=0, column=2, padx=8)
        ttk.Checkbutton(observation, text='Then OFF after cooling', variable=self.led_off).grid(row=0, column=3)
        self.observation_button = ttk.Button(observation, text='Save observation and audit',
                                             command=self.save_observation, state='disabled')
        self.observation_button.grid(row=1, column=0, columnspan=4, sticky='w', pady=(8, 0))

    def entry(self, parent, row, label, variable, browse=False):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky='w', padx=(0, 12))
        entry = ttk.Entry(parent, textvariable=variable)
        entry.grid(row=row, column=1, sticky='ew', pady=3)
        self.inputs.append(entry)
        if browse:
            def choose():
                path = filedialog.askopenfilename(parent=self.root, title=label, initialdir=ROOT)
                if path:
                    variable.set(path)
            button = ttk.Button(parent, text='Browse…', command=choose)
            button.grid(row=row, column=2, padx=(8, 0))
            self.inputs.append(button)

    def refresh_ports(self):
        ports = [port.device for port in list_ports.comports()]
        self.ports.configure(values=ports)
        if self.port.get() not in ports and len(ports) == 1:
            self.port.set(ports[0])

    def refresh_interfaces(self):
        directory = self.wireshark_dir.get().strip()

        def find():
            try:
                self.events.put(('interfaces', list_interfaces(directory)))
            except Exception as error:
                self.events.put(('capture', str(error)))
        threading.Thread(target=find, name='capture-interfaces', daemon=True).start()

    def settings(self):
        capture_config = None
        if self.capture_enabled.get():
            interface = self.capture_interface.get().strip()
            if interface.split('.', 1)[0].isdigit() and '. ' in interface:
                interface = interface.split('. ', 1)[1].split(' (', 1)[0]
            capture_config = CaptureConfig(interface, self.capture_pico_ip.get().strip(),
                self.capture_broker_ip.get().strip(), int(self.capture_port.get()), self.wireshark_dir.get().strip())
        settings = ExperimentSettings(port=self.port.get().strip(),
                                      broker_executable=self.broker_exe.get().strip(),
                                      broker_config=Path(self.broker_config.get()).resolve(),
                                      client_config=Path(self.client_config.get()).resolve(),
                                      duration_s=int(self.duration.get()),
                                      on_c=float(self.on_c.get()), off_c=float(self.off_c.get()),
                                      manage_broker=self.manage_broker.get(),
                                      deploy_sources=self.deploy.get(),
                                      defense_mode=self.defense_mode.get(),
                                      padding_target_bytes=int(self.padding_target.get()),
                                      workload_mode=self.workload_mode.get(),
                                      seed=int(self.seed.get()) if self.workload_mode.get() == 'scheduled'
                                      and not self.schedule_file.get() else 31,
                                      episodes=int(self.episodes.get()) if self.workload_mode.get() == 'scheduled'
                                      and not self.schedule_file.get() else 15,
                                      schedule_file=Path(self.schedule_file.get()).resolve()
                                      if self.schedule_file.get() else None,
                                      capture_config=capture_config)
        settings.validate()
        return settings

    def start(self):
        if self.worker is not None and self.worker.is_alive():
            return
        try:
            settings = self.settings()
            self.live_models = self.live_preview = None
            if self.live_enabled.get():
                if settings.workload_mode != 'real-demo' or settings.capture_config is None:
                    raise ValueError('Live inference needs real-demo workload and packet capture enabled.')
                if settings.padding_target_bytes != 320 and settings.defense_mode in ('D1', 'D3'):
                    raise ValueError('The frozen padded models require 320-byte payloads.')
                if settings.duration_s < 25:
                    raise ValueError('Live inference needs at least 25 s for SYN, warmup and a completed window.')
                from live_alarm_inference import FrozenAlarmModels
                self.live_models = FrozenAlarmModels(self.model_run)
        except (ValueError, OSError, CaptureError) as error:
            messagebox.showerror('Check experiment setup', str(error), parent=self.root)
            return
        self.controller = ExperimentController(settings, self.notify_experiment)
        self.offsets.clear()
        self.first_elapsed = None
        self.led_on.set(False)
        self.led_off.set(False)
        extra = 22 if settings.workload_mode in ('scheduled', 'm16-stress', 'm18-integration') else 0
        self.progress.configure(maximum=settings.duration_s + extra, value=0)
        for pane in self.panes.values():
            pane.configure(state='normal')
            pane.delete('1.0', 'end')
            pane.configure(state='disabled')
        self.folder_text.set('Creating a dated run folder under data/experiments/…')
        self.folder_button.configure(state='disabled')
        self.set_running(True)
        self.status_text.set('Preparing experiment…')
        self.worker = threading.Thread(target=self.run_worker, name='experiment', daemon=False)
        self.worker.start()

    def notify_experiment(self, kind, message):
        self.events.put((kind, message))
        if kind == 'capture' and self.live_models is not None and self.live_preview is None:
            from live_alarm_capture import LiveAlarmPreview
            settings = self.controller.settings
            self.live_preview = LiveAlarmPreview(settings.capture_config, self.live_models,
                settings.defense_mode, self.controller.output / 'live-demo',
                lambda text: self.events.put(('live_prediction', text)), duration_s=settings.duration_s)
            self.events.put(('live_prediction',
                'REAL SENSOR DEMO: model predicts activation OR clearing onset, not current alarm state. '
                'Training used simulated workloads; live accuracy is unmeasured. D3 primary always predicts positive.'))
            self.live_preview.start()
        if kind == 'cleanup' and self.live_preview is not None:
            self.live_preview.stop()

    def run_worker(self):
        try:
            self.controller.run()
        except Exception as error:
            self.events.put(('failed', str(error)))
        finally:
            if self.live_preview is not None:
                try:
                    self.live_preview.finish(self.controller.output)
                except Exception as error:
                    self.events.put(('live_prediction', 'Live replay check failed: ' + str(error)))
            self.events.put(('done', ''))

    def set_running(self, running):
        for widget in self.inputs:
            widget.configure(state='disabled' if running else 'normal')
        self.start_button.configure(state='disabled' if running else 'normal')
        self.stop_button.configure(state='normal' if running else 'disabled')
        can_observe = self.controller is not None and self.controller.finished and not running
        if can_observe and self.controller.settings.workload_mode != 'real-demo':
            can_observe = False
        self.observation_button.configure(state='normal' if can_observe else 'disabled')

    def stop(self):
        if self.controller is not None:
            self.controller.stop()
            self.stop_button.configure(state='disabled')
            self.status_text.set('Stopping; waiting for board operations and configuration restoration…')

    def save_observation(self):
        try:
            self.controller.save_observation(self.observer.get(), self.led_on.get(), self.led_off.get())
        except (ValueError, OSError) as error:
            messagebox.showerror('LED observation', str(error), parent=self.root)

    def open_folder(self):
        if self.controller is not None and self.controller.output is not None:
            try:
                os.startfile(str(self.controller.output))
            except (OSError, AttributeError) as error:
                messagebox.showinfo('Log folder', str(self.controller.output) + '\n' + str(error),
                                    parent=self.root)

    def append(self, pane, text):
        pane.configure(state='normal')
        pane.insert('end', text)
        # Bound the desktop view; the full evidence remains on disk.
        if int(pane.index('end-1c').split('.')[0]) > 1200:
            pane.delete('1.0', 'end-1000l')
        pane.see('end')
        pane.configure(state='disabled')

    def poll(self):
        done = False
        for _ in range(100):
            try:
                kind, message = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == 'done':
                self.set_running(False)
                done = True
            elif kind == 'interfaces':
                self.capture_interfaces.configure(values=message)
                if not self.capture_interface.get():
                    preferred = next((value for value in message if '(Wi-Fi)' in value), None)
                    if preferred:
                        self.capture_interface.set(preferred)
            elif kind == 'output':
                self.folder_text.set(message)
                self.folder_button.configure(state='normal')
            elif kind == 'live_prediction':
                self.append(self.panes['Live predictions'], message + '\n')
            else:
                self.status_text.set(message)
                self.append(self.panes['Activity'], '[' + kind + '] ' + message + '\n')
        if self.controller is not None and self.controller.output is not None:
            files = {'device.log': 'Device', 'subscriber.log': 'Subscriber',
                     'broker.log': 'Broker', 'broker-startup.log': 'Broker', 'broker-check.log': 'Setup',
                     'deployment.log': 'Setup', 'pcaps/dumpcap.log': 'Capture',
                     'pcaps/worker.log': 'Capture'}
            for name, pane in files.items():
                path = self.controller.output / name
                try:
                    with path.open('rb') as log:
                        log.seek(self.offsets.get(name, 0))
                        chunk = log.read(32768)
                        self.offsets[name] = log.tell()
                except OSError:
                    continue
                if not chunk:
                    continue
                text = chunk.decode('utf-8', errors='replace')
                self.append(self.panes[pane], text)
                if name == 'device.log':
                    elapsed = re.findall(r'(?:^|\n)elapsed_s=([\d.]+)', text)
                    if elapsed:
                        if self.first_elapsed is None:
                            self.first_elapsed = float(elapsed[0])
                        self.progress.configure(value=max(0, float(elapsed[-1]) - self.first_elapsed))
        if self.closing and done:
            self.root.destroy()
            return
        self.root.after(200, self.poll)

    def close(self):
        if self.worker is not None and self.worker.is_alive():
            self.closing = True
            self.stop()
        else:
            self.root.destroy()


def main():
    root = tk.Tk()
    ExperimentApp(root)
    root.mainloop()


if __name__ == '__main__':
    main()
