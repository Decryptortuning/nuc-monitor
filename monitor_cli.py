#!/usr/bin/env python3
"""
Simple CLI monitor for NUC Hades Canyon.
Outputs real-time hardware stats in a compact format.
"""

import sys
import time
import argparse
from rich.console import Console
from rich.live import Live
from rich.table import Table
from rich.panel import Panel
from rich.layout import Layout
from rich.text import Text

from hardware import HardwareMonitor


def temp_color(temp: float, warn: float = 80, crit: float = 95) -> str:
    if temp >= crit:
        return "red"
    elif temp >= warn:
        return "yellow"
    return "green"


def usage_color(pct: float) -> str:
    if pct >= 90:
        return "red"
    elif pct >= 70:
        return "yellow"
    return "green"


def make_bar(value: float, max_val: float, width: int = 20) -> str:
    """Create a simple progress bar."""
    filled = int(width * min(value, max_val) / max_val) if max_val else 0
    return "█" * filled + "░" * (width - filled)


def generate_display(monitor: HardwareMonitor) -> Layout:
    """Generate the display layout."""
    layout = Layout()
    layout.split_column(
        Layout(name="top", ratio=2),
        Layout(name="bottom", ratio=1),
    )
    layout["top"].split_row(
        Layout(name="cpu"),
        Layout(name="gpu"),
    )
    layout["bottom"].split_row(
        Layout(name="memory"),
        Layout(name="system"),
    )

    # CPU Panel
    cpu = monitor.cpu
    cpu_table = Table(show_header=False, box=None, padding=0)
    cpu_table.add_column("L", width=10)
    cpu_table.add_column("V", width=12, justify="right")
    cpu_table.add_column("B", width=22)

    avg_usage = sum(c.usage_pct for c in cpu.cores) / len(cpu.cores) if cpu.cores else 0

    cpu_table.add_row(
        "Package",
        f"[{temp_color(cpu.package_temp_c)}]{cpu.package_temp_c:.0f}C[/]",
        f"[{temp_color(cpu.package_temp_c)}]{make_bar(cpu.package_temp_c, 100)}[/]"
    )
    cpu_table.add_row(
        "Power",
        f"[cyan]{cpu.package_power_w:.1f}W[/]",
        f"[cyan]{make_bar(cpu.package_power_w, 100)}[/]"
    )
    cpu_table.add_row(
        "Usage",
        f"[{usage_color(avg_usage)}]{avg_usage:.0f}%[/]",
        f"[{usage_color(avg_usage)}]{make_bar(avg_usage, 100)}[/]"
    )

    # Core sparkline
    core_text = "Cores: "
    for c in cpu.cores:
        style = usage_color(c.usage_pct)
        core_text += f"[{style}]▌[/]" if c.usage_pct > 50 else "[dim]▌[/]"

    layout["cpu"].update(Panel(
        cpu_table,
        title=f"[bold cyan]CPU[/] {cpu.cores[0].freq_mhz}MHz",
        subtitle=core_text,
        border_style="cyan"
    ))

    # GPU Panel (AMD)
    gpu = monitor.amd_gpu
    gpu_table = Table(show_header=False, box=None, padding=0)
    gpu_table.add_column("L", width=10)
    gpu_table.add_column("V", width=12, justify="right")
    gpu_table.add_column("B", width=22)

    gpu_table.add_row(
        "GPU",
        f"[{usage_color(gpu.gpu_busy_pct)}]{gpu.gpu_busy_pct}%[/]",
        f"[{usage_color(gpu.gpu_busy_pct)}]{make_bar(gpu.gpu_busy_pct, 100)}[/]"
    )
    vram_pct = (gpu.vram_used_mb / gpu.vram_total_mb * 100) if gpu.vram_total_mb else 0
    gpu_table.add_row(
        "VRAM",
        f"[{usage_color(vram_pct)}]{gpu.vram_used_mb}MB[/]",
        f"[{usage_color(vram_pct)}]{make_bar(vram_pct, 100)}[/]"
    )
    gpu_table.add_row(
        "Temp",
        f"[{temp_color(gpu.temp_edge_c, 70, 85)}]{gpu.temp_edge_c:.0f}C[/]",
        f"[{temp_color(gpu.temp_edge_c, 70, 85)}]{make_bar(gpu.temp_edge_c, 90)}[/]"
    )
    gpu_table.add_row(
        "Power",
        f"[magenta]{gpu.power_w:.1f}W[/]",
        f"[magenta]{make_bar(gpu.power_w, gpu.power_cap_w)}[/]"
    )

    layout["gpu"].update(Panel(
        gpu_table,
        title=f"[bold magenta]AMD Vega M[/] {gpu.sclk_mhz}MHz",
        subtitle=f"PCIe {gpu.pcie_speed} x{gpu.pcie_width}",
        border_style="magenta"
    ))

    # Memory Panel
    mem = monitor.memory
    mem_table = Table(show_header=False, box=None, padding=0)
    mem_table.add_column("L", width=8)
    mem_table.add_column("V", width=18, justify="right")
    mem_table.add_column("B", width=18)

    used_pct = (mem.used_mb / mem.total_mb * 100) if mem.total_mb else 0
    mem_table.add_row(
        "RAM",
        f"[{usage_color(used_pct)}]{mem.used_mb}/{mem.total_mb}MB[/]",
        f"[{usage_color(used_pct)}]{make_bar(used_pct, 100, 18)}[/]"
    )

    layout["memory"].update(Panel(mem_table, title="[bold green]Memory[/]", border_style="green"))

    # System Panel
    sys_data = monitor.system
    nvme = monitor.nvme

    sys_table = Table(show_header=False, box=None, padding=0)
    sys_table.add_column("L", width=8)
    sys_table.add_column("V", width=10, justify="right")

    sys_table.add_row("PCH", f"[{temp_color(sys_data.pch_temp_c, 60, 80)}]{sys_data.pch_temp_c:.0f}C[/]")
    sys_table.add_row("NVMe", f"[{temp_color(nvme.temp_c, 60, 75)}]{nvme.temp_c:.0f}C[/]")
    sys_table.add_row("WiFi", f"[{temp_color(sys_data.wifi_temp_c, 60, 80)}]{sys_data.wifi_temp_c:.0f}C[/]")
    sys_table.add_row("Load", f"[yellow]{sys_data.load_avg[0]:.1f}[/]")

    layout["system"].update(Panel(sys_table, title="[bold yellow]System[/]", border_style="yellow"))

    return layout


def main():
    parser = argparse.ArgumentParser(description="NUC Hades Canyon Hardware Monitor")
    parser.add_argument("-i", "--interval", type=float, default=1.0, help="Update interval in seconds")
    parser.add_argument("-o", "--once", action="store_true", help="Run once and exit")
    args = parser.parse_args()

    console = Console()
    monitor = HardwareMonitor()

    if args.once:
        monitor.update_all()
        console.print(generate_display(monitor))
        return

    with Live(generate_display(monitor), console=console, refresh_per_second=2) as live:
        try:
            while True:
                monitor.update_all()
                live.update(generate_display(monitor))
                time.sleep(args.interval)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
