"""python -m plc_notebook install | uninstall | stop    (Jupyter itself starts it with -f <connection file>)"""
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

KERNEL_NAME = "plc-st"
LABEXTENSION = Path(sys.prefix) / "share" / "jupyter" / "labextensions" / "plc-notebook"


def install():
    from jupyter_client.kernelspec import KernelSpecManager
    spec = {"argv": [sys.executable, "-Xfrozen_modules=off", "-m", "plc_notebook", "-f", "{connection_file}"],
            "display_name": "PLC (Structured Text)", "language": "structured-text", "interrupt_mode": "signal"}
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "kernel.json").write_text(json.dumps(spec, indent=1), encoding="utf-8")
        dest = KernelSpecManager().install_kernel_spec(d, KERNEL_NAME, prefix=sys.prefix)
    print(f"Installed the kernel 'PLC (Structured Text)' in {dest}")
    install_labextension(LABEXTENSION)
    print(f"Installed the template menu and the library for JupyterLab in {LABEXTENSION}")


def install_labextension(dest):
    source = Path(__file__).parent / "labextension"
    code = (source / "extension.js").read_bytes()
    package = json.loads((source / "package.json").read_text(encoding="utf-8"))
    # A new name for changed code, so that browsers do not keep using the old file.
    entry = f"static/remoteEntry.{hashlib.sha256(code).hexdigest()[:16]}.js"
    package["jupyterlab"]["_build"]["load"] = entry
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(source / "schemas", dest / "schemas")
    (dest / "static").mkdir()
    (dest / entry).write_bytes(code)
    (dest / "package.json").write_text(json.dumps(package, indent=2), encoding="utf-8")


def uninstall():
    from jupyter_client.kernelspec import KernelSpecManager, NoSuchKernel
    try:
        KernelSpecManager().remove_kernel_spec(KERNEL_NAME)
    except NoSuchKernel:
        pass
    if LABEXTENSION.exists():
        shutil.rmtree(LABEXTENSION)
    print("Removed the kernel, the template menu and the library sidebar.")


def main():
    if sys.argv[1:] == ["install"]:
        install()
    elif sys.argv[1:] == ["uninstall"]:
        uninstall()
    elif sys.argv[1:] == ["stop"]:
        from .client import stop_runtime
        print("PLC runtime stopped." if stop_runtime() else "No PLC runtime is running.")
    elif "-f" in sys.argv:
        from ipykernel.kernelapp import IPKernelApp
        from .kernel import PlcKernel
        IPKernelApp.launch_instance(kernel_class=PlcKernel)
    else:
        sys.exit("Usage: python -m plc_notebook install | uninstall | stop")


if __name__ == "__main__":
    main()
