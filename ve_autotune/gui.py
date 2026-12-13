"""Tkinter GUI for the VE/AFR Auto-Tune tool.

Two tabs: "Logowanie" (live serial logging) and "Tuning" (generate a
corrected .msq from a log). Both are thin views over already-tested,
Tk-free logic (ve_autotune.tuning.run_tune and
ve_autotune.gui_controller.LogController) -- this module itself is not
unit tested (see the plan's Task 5/6 notes); it only wires widgets to
that logic.
"""

import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from ve_autotune.cli import list_available_ports
from ve_autotune.config import Config
from ve_autotune.gui_controller import (
    DoneMsg,
    ErrorMsg,
    LogController,
    SampleMsg,
    format_preview_lambda_afr,
)
from ve_autotune.tuning import TuneResult, run_tune

LIVE_CHANNEL_LABELS = [
    ("RPMValue", "RPM"),
    ("MAPValue", "MAP (kPa)"),
    ("TPSValue", "TPS (%)"),
    ("lambdaValue", "Lambda (AFR = ×14,7, tylko podgląd)"),
    ("coolant", "Płyn chłodzący (°C)"),
    ("intake", "Powietrze dolotowe (°C)"),
    ("VBatt", "Napięcie akumulatora (V)"),
]


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("VE/AFR Auto-Tune — rusEFI")
        self.geometry("640x520")

        notebook = ttk.Notebook(self)
        notebook.pack(fill="both", expand=True)

        self._logowanie_tab = ttk.Frame(notebook)
        self._tuning_tab = ttk.Frame(notebook)
        notebook.add(self._logowanie_tab, text="Logowanie")
        notebook.add(self._tuning_tab, text="Tuning")

        self._log_controller: LogController | None = None
        self._tune_thread: threading.Thread | None = None
        self._channel_value_vars: dict[str, tk.StringVar] = {}
        self._sample_count_var = tk.StringVar(value="Próbek: 0")
        self._sample_count = 0

        self._build_logowanie_tab(self._logowanie_tab)
        self._build_tuning_tab(self._tuning_tab)

        self.protocol("WM_DELETE_WINDOW", self._on_closing)

    def _on_closing(self) -> None:
        # If logging is running, stop it and wait for the background
        # thread to actually flush and close the CSV file before we tear
        # the window down -- otherwise closing mid-run can kill the
        # thread before its `with open(...)` block ever flushes,
        # silently losing the end of the log (final review, Important
        # #1). stop_and_join is the Tk-free, unit-tested part of this;
        # this method only wires it to the window's close event.
        if self._log_controller is not None:
            self._log_controller.stop_and_join(timeout=2.0)
        if self._tune_thread is not None and self._tune_thread.is_alive():
            # Can't cancel an in-progress tune.save(); give it a moment to
            # finish writing rather than risk a truncated .msq.
            self._tune_thread.join(timeout=5.0)
        self.destroy()

    # ------------------------------------------------------------------
    # Tuning tab
    # ------------------------------------------------------------------
    def _build_tuning_tab(self, parent: ttk.Frame) -> None:
        self._in_msq_var = tk.StringVar()
        self._log_csv_var = tk.StringVar()
        self._out_msq_var = tk.StringVar()
        self._coverage_min_var = tk.StringVar(value="3")
        self._smoothing_pct_var = tk.StringVar(value="15.0")
        self._max_change_pct_var = tk.StringVar(value="25.0")
        self._update_lambda_var = tk.BooleanVar(value=False)

        self._add_file_row(parent, 0, "Stary plik .msq:", self._in_msq_var, save=False)
        self._add_file_row(parent, 1, "Plik logu .csv:", self._log_csv_var, save=False)
        self._add_file_row(parent, 2, "Nowy plik .msq:", self._out_msq_var, save=True)

        options = ttk.Frame(parent)
        options.grid(row=3, column=0, columnspan=3, sticky="w", padx=8, pady=(8, 0))
        self._add_labeled_entry(options, 0, "Min. próbek na komórkę:", self._coverage_min_var)
        self._add_labeled_entry(options, 1, "Wygładzanie (%):", self._smoothing_pct_var)
        self._add_labeled_entry(options, 2, "Maks. zmiana komórki (%):", self._max_change_pct_var)
        ttk.Checkbutton(
            options, text="Koryguj też lambdaTable", variable=self._update_lambda_var
        ).grid(row=0, column=4, rowspan=2, padx=16)

        self._tune_button = ttk.Button(parent, text="Generuj", command=self._on_generate_clicked)
        self._tune_button.grid(row=4, column=0, pady=8, padx=8, sticky="w")

        self._tune_report = tk.Text(parent, height=18, state="disabled", wrap="word")
        self._tune_report.grid(row=5, column=0, columnspan=3, sticky="nsew", padx=8, pady=8)
        parent.rowconfigure(5, weight=1)
        parent.columnconfigure(1, weight=1)

        self._tune_queue: queue.Queue = queue.Queue()

    def _add_file_row(self, parent, row, label, var, *, save: bool) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", padx=8, pady=4)
        ttk.Entry(parent, textvariable=var, width=48).grid(row=row, column=1, sticky="we", padx=4)

        def pick():
            path = (
                filedialog.asksaveasfilename(defaultextension=".msq")
                if save
                else filedialog.askopenfilename()
            )
            if path:
                var.set(path)

        ttk.Button(parent, text="Wybierz…", command=pick).grid(row=row, column=2, padx=4)

    def _add_labeled_entry(self, parent, row, label, var) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w")
        ttk.Entry(parent, textvariable=var, width=8).grid(row=row, column=1, sticky="w", padx=(4, 0))

    def _on_generate_clicked(self) -> None:
        try:
            coverage_min = int(self._coverage_min_var.get())
            smoothing_pct = float(self._smoothing_pct_var.get())
            max_change_pct = float(self._max_change_pct_var.get())
        except ValueError:
            messagebox.showerror(
                "Błędne dane", "Pola liczbowe muszą zawierać poprawne liczby."
            )
            return

        cfg = Config(
            command="tune",
            in_msq=self._in_msq_var.get(),
            log_path=self._log_csv_var.get(),
            out_msq=self._out_msq_var.get(),
            coverage_min=coverage_min,
            smoothing_pct=smoothing_pct,
            max_change_pct=max_change_pct,
            update_lambda_targets=self._update_lambda_var.get(),
        )

        self._tune_button.state(["disabled"])

        def worker():
            try:
                result = run_tune(cfg)
            except Exception as e:  # noqa: BLE001 - never let the worker die silently
                result = TuneResult(
                    success=False,
                    report_text=f"Nieoczekiwany błąd: {e}",
                    report_path="",
                    error=f"Nieoczekiwany błąd: {e}",
                )
            self._tune_queue.put(result)

        self._tune_thread = threading.Thread(target=worker, daemon=True)
        self._tune_thread.start()
        self.after(100, self._poll_tune_queue)

    def _poll_tune_queue(self) -> None:
        try:
            result = self._tune_queue.get_nowait()
        except queue.Empty:
            self.after(100, self._poll_tune_queue)
            return

        self._tune_button.state(["!disabled"])
        if result.report_path == "":
            # Never got far enough to write a report file at all (bad
            # paths, unreadable log/msq) -- a dialog, not the text box.
            messagebox.showerror("Nie udało się wygenerować mapy", result.error or result.report_text)
            return

        self._tune_report.configure(state="normal")
        self._tune_report.delete("1.0", "end")
        self._tune_report.insert("1.0", result.report_text)
        self._tune_report.configure(state="disabled")

        if result.success:
            messagebox.showinfo(
                "Zapisano nową mapę",
                f"Zapisano: {self._out_msq_var.get()}\nRaport: {result.report_path}",
            )
        else:
            # Coverage/safety-rail refusal: the full report is already in
            # the text box above, but it's easy to miss a single
            # "NOT WRITTEN:" line in a long report, so also flag it with
            # a dialog (final review, Important #3) -- nothing was
            # written, and that must not look like a quiet success.
            messagebox.showwarning(
                "Nic nie zapisano",
                f"Odmówiono zapisu: {result.error}\n\nSzczegóły w raporcie poniżej.",
            )

    # ------------------------------------------------------------------
    # Logowanie tab
    # ------------------------------------------------------------------
    def _build_logowanie_tab(self, parent: ttk.Frame) -> None:
        self._port_var = tk.StringVar()
        self._ini_var = tk.StringVar()
        self._csv_out_var = tk.StringVar()

        ttk.Label(parent, text="Port COM:").grid(row=0, column=0, sticky="w", padx=8, pady=4)
        self._port_combo = ttk.Combobox(parent, textvariable=self._port_var, width=20)
        self._port_combo.grid(row=0, column=1, sticky="w")
        ttk.Button(parent, text="Odśwież", command=self._refresh_ports).grid(
            row=0, column=2, padx=4
        )
        self._refresh_ports()

        self._add_file_row(parent, 1, "Plik .ini:", self._ini_var, save=False)
        self._add_file_row(parent, 2, "Plik wyjściowy .csv:", self._csv_out_var, save=True)

        self._start_button = ttk.Button(parent, text="Start", command=self._on_start_clicked)
        self._stop_button = ttk.Button(
            parent, text="Stop", command=self._on_stop_clicked, state="disabled"
        )
        self._start_button.grid(row=3, column=0, pady=8, padx=8, sticky="w")
        self._stop_button.grid(row=3, column=1, pady=8, sticky="w")

        live = ttk.Frame(parent)
        live.grid(row=4, column=0, columnspan=3, sticky="w", padx=8, pady=8)
        for i, (key, label) in enumerate(LIVE_CHANNEL_LABELS):
            var = tk.StringVar(value="—")
            self._channel_value_vars[key] = var
            ttk.Label(live, text=label + ":").grid(row=i, column=0, sticky="w")
            ttk.Label(live, textvariable=var).grid(row=i, column=1, sticky="w", padx=(8, 0))

        ttk.Label(parent, textvariable=self._sample_count_var).grid(
            row=5, column=0, columnspan=2, sticky="w", padx=8
        )

        self._log_status_var = tk.StringVar(value="")
        ttk.Label(parent, textvariable=self._log_status_var, foreground="red").grid(
            row=6, column=0, columnspan=3, sticky="w", padx=8
        )

    def _refresh_ports(self) -> None:
        self._port_combo["values"] = list_available_ports()

    def _on_start_clicked(self) -> None:
        cfg = Config(
            command="log",
            port=self._port_var.get(),
            ini_path=self._ini_var.get(),
            log_path=self._csv_out_var.get(),
        )
        self._log_controller = LogController(cfg)
        error = self._log_controller.start()
        if error is not None:
            messagebox.showerror("Nie można rozpocząć logowania", error.message)
            return

        self._start_button.state(["disabled"])
        self._stop_button.state(["!disabled"])
        self._port_combo.state(["disabled"])
        self._log_status_var.set("")
        self._sample_count = 0
        self._sample_count_var.set("Próbek: 0")
        self.after(100, self._poll_log_queue)

    def _on_stop_clicked(self) -> None:
        if self._log_controller is not None:
            self._log_controller.stop()

    def _poll_log_queue(self) -> None:
        if self._log_controller is None:
            return
        done = False
        for msg in self._log_controller.poll():
            if isinstance(msg, SampleMsg):
                for key, var in self._channel_value_vars.items():
                    if key in msg.row:
                        var.set(
                            format_preview_lambda_afr(msg.row[key])
                            if key == "lambdaValue"
                            else str(msg.row[key])
                        )
                self._sample_count += 1
                self._sample_count_var.set(f"Próbek: {self._sample_count}")
            elif isinstance(msg, ErrorMsg):
                self._log_status_var.set(msg.message)
                messagebox.showerror("Logowanie przerwane", msg.message)
            elif isinstance(msg, DoneMsg):
                self._sample_count_var.set(f"Próbek: {msg.count}")
                done = True

        if done:
            self._start_button.state(["!disabled"])
            self._stop_button.state(["disabled"])
            self._port_combo.state(["!disabled"])
        else:
            self.after(100, self._poll_log_queue)
