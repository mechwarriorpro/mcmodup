"""Local desktop entry point for the installed updater."""

from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
import webbrowser

from . import MINECRAFT_VERSION, NEOFORGE_VERSION, SOURCE_VERSIONS
from .inputs import InputError


def launch() -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    from .native_pack import inventory
    from .pack_ui import create_server
    from .rewrite import Options, REPORT, rewrite
    from .rewrite_ai import Endpoint

    root = tk.Tk()
    root.title("MCModUp")
    root.minsize(690, 565)
    root.geometry("760x595")
    outer = ttk.Frame(root, padding=20)
    outer.pack(fill="both", expand=True)
    ttk.Label(outer, text="MCModUp", font=("Segoe UI", 21, "bold")).pack(anchor="w")
    ttk.Label(outer, text=f"Legacy mod updater · Minecraft {MINECRAFT_VERSION} / NeoForge {NEOFORGE_VERSION}").pack(anchor="w", pady=(0, 14))
    tabs = ttk.Notebook(outer)
    tabs.pack(fill="both", expand=True)
    pack_tab, rewrite_tab = (ttk.Frame(tabs, padding=14) for _ in range(2))
    tabs.add(pack_tab, text="Pack Workbench")
    tabs.add(rewrite_tab, text="Rewrite an Original (Preview)")
    status = tk.StringVar(root, "Choose a pack or an original mod to get started.")
    ttk.Label(outer, textvariable=status, wraplength=640).pack(fill="x", pady=(12, 0))

    def intro(tab, text):
        tab.columnconfigure(1, weight=1)
        ttk.Label(tab, text=text, wraplength=635, justify="left").grid(row=0, column=0, columnspan=3, sticky="w", pady=(2, 12))

    def field(tab, row, label, kind=None, default=""):
        value = tk.StringVar(root, default)
        ttk.Label(tab, text=label).grid(row=row, column=0, sticky="w", padx=(0, 12), pady=4)
        ttk.Entry(tab, textvariable=value).grid(row=row, column=1, sticky="ew", pady=4)
        if kind:
            def browse():
                if kind == "out":
                    parent = filedialog.askdirectory(parent=root, title="Choose a parent for the new output folder")
                    chosen = str(Path(parent) / "MCModUp-Output") if parent else ""
                elif kind == "folder":
                    chosen = filedialog.askdirectory(parent=root, title=label)
                else:
                    filetypes = [("Mod archives", "*.jar *.zip")] if kind == "archive" else [("Java archives", "*.jar")] if kind == "jar" else [("Programs", "*.exe"), ("All files", "*")]
                    chosen = filedialog.askopenfilename(parent=root, title=label, filetypes=filetypes)
                if chosen:
                    value.set(chosen)
            ttk.Button(tab, text="Browse…", command=browse).grid(row=row, column=2, padx=(8, 0), pady=4)
        return value

    intro(pack_tab, "Open the local browser workbench to compare installed legacy and NeoForge packs and select updates. "
                    "Leave the new output folder empty to inspect without staging files.")
    source = field(pack_tab, 1, "Legacy instance folder", "folder")
    target = field(pack_tab, 2, "NeoForge instance folder", "folder")
    pack_output = field(pack_tab, 3, "New output folder", "out")

    intro(rewrite_tab, "Build a native rewrite from an original .jar or .zip. Requires JDK 21, Vineflower, and a configured model. "
                       "Running a rewrite sends decompiled code to the API base you enter. This does not establish full parity.")
    original = field(rewrite_tab, 1, "Original archive", "archive")
    output = field(rewrite_tab, 2, "New output folder", "out")
    vineflower = field(rewrite_tab, 3, "Vineflower JAR", "jar")
    api = field(rewrite_tab, 4, "Model API base", default="http://127.0.0.1:11434/v1")
    model = field(rewrite_tab, 5, "Model name")
    key_env = field(rewrite_tab, 6, "API key variable (optional)")
    oracle = field(rewrite_tab, 7, "Trusted observer (optional)", "exe")
    version = tk.StringVar(root, "Detect")
    ttk.Label(rewrite_tab, text="Original Minecraft").grid(row=8, column=0, sticky="w")
    ttk.Combobox(rewrite_tab, textvariable=version, values=("Detect", *SOURCE_VERSIONS), state="readonly", width=12).grid(row=8, column=1, sticky="w", pady=4)
    preview = tk.BooleanVar(root)
    ttk.Checkbutton(rewrite_tab, text="Allow an unverified preview", variable=preview).grid(row=9, column=0, columnspan=3, sticky="w", pady=4)

    messages = SimpleQueue()
    pending = False
    server = None
    closing = False

    def build(work, finished, busy_message):
        nonlocal pending
        if pending:
            return
        pending = True
        status.set(busy_message)
        for button in (start_button, rewrite_button):
            button.state(["disabled"])

        def worker():
            try:
                result = work()
            except Exception as exc:
                messages.put((show_error, str(exc)))
            else:
                messages.put((finished, result))
        Thread(target=worker, name="mcmodup-worker", daemon=True).start()

    def show_error(error):
        status.set(error if len(error) < 240 else error[:237] + "…")
        messagebox.showerror("MCModUp", error[-2400:], parent=root)

    def poll():
        nonlocal pending
        try:
            callback, value = messages.get_nowait()
        except Empty:
            pass
        else:
            pending = False
            start_button.state(["!disabled"])
            rewrite_button.state(["!disabled"])
            callback(value)
        if not closing or pending:
            root.after(120, poll)

    def path(value, label):
        text = value.get().strip()
        if not text:
            raise InputError(f"Choose {label} first.")
        return Path(text).expanduser()

    def open_browser():
        if server:
            url = f"http://127.0.0.1:{server.server_port}/"
            status.set(f"Workbench running at {url} — keep MCModUp open while using it.")
            if not webbrowser.open(url):
                messagebox.showinfo("Open the Workbench", f"Copy this address into your browser:\n{url}", parent=root)

    def start_pack():
        if server:
            open_browser()
            return
        try:
            old, new = path(source, "a legacy instance folder"), path(target, "a NeoForge instance folder")
            destination = path(pack_output, "a new output folder") if pack_output.get().strip() else None
        except InputError as exc:
            show_error(str(exc))
            return

        def ready(result):
            nonlocal server
            server = result
            # Finish any in-flight staging before closing the desktop window.
            server.daemon_threads = False
            server.RequestHandlerClass.timeout = 20
            Thread(target=server.serve_forever, name="mcmodup-workbench", daemon=True).start()
            start_button.configure(text="Open in Browser")
            stop_button.state(["!disabled"])
            open_browser()

        build(lambda: create_server(inventory(old, new), destination, "127.0.0.1", 0, output_pack=True), ready,
              "Scanning the installed instances…")

    def stop_pack():
        if pending or server is None:
            return
        running = server
        stop_button.state(["disabled"])

        def stop():
            running.shutdown()
            running.server_close()

        def stopped(_):
            nonlocal server
            server = None
            start_button.configure(text="Open Workbench")
            status.set("Workbench stopped.")
            if closing:
                root.destroy()

        build(stop, stopped, "Closing the workbench after any current requests finish…")

    def start_rewrite():
        try:
            jar = path(original, "an original archive")
            if not jar.is_file():
                raise InputError("Choose the original .jar or .zip file, not a directory.")
            opts = Options(output=path(output, "a new output folder"), vineflower=path(vineflower, "a Vineflower JAR"),
                           source_version=None if version.get() == "Detect" else version.get(),
                           oracle=path(oracle, "a trusted observer") if oracle.get().strip() else None, allow_preview=preview.get())
            endpoint = Endpoint(api.get().strip(), model.get().strip(), key_env.get().strip() or None)
        except (InputError, OSError) as exc:
            show_error(str(exc))
            return
        if not messagebox.askokcancel("Send decompiled source?", f"Allow this original's decompiled code to be sent to {endpoint.base_url}?", parent=root):
            return

        def finished(report):
            report_path = opts.output.resolve() / REPORT
            heading = "Native preview created" if report["ready"] else "No JAR staged"
            status.set(f"{heading}. Report: {report_path}")
            messagebox.showinfo(heading, f"See the report for original assets, checks and gaps:\n{report_path}", parent=root)

        build(lambda: rewrite(jar, opts, endpoint), finished, "Decompiling, generating and building a native rewrite…")

    def close():
        nonlocal closing
        if pending:
            messagebox.showinfo("MCModUp is busy", "Wait for the current operation before closing.", parent=root)
        elif server:
            closing = True
            stop_pack()
        else:
            root.destroy()

    start_button = ttk.Button(pack_tab, text="Open Workbench", command=start_pack)
    start_button.grid(row=4, column=1, sticky="w", pady=10)
    stop_button = ttk.Button(pack_tab, text="Stop Workbench", command=stop_pack, state="disabled")
    stop_button.grid(row=4, column=2, pady=10)
    rewrite_button = ttk.Button(rewrite_tab, text="Build Native Rewrite", command=start_rewrite)
    rewrite_button.grid(row=10, column=1, sticky="w", pady=(6, 4))
    root.protocol("WM_DELETE_WINDOW", close)
    root.after(120, poll)
    root.mainloop()
    return 0
