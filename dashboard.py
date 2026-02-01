#!/usr/bin/env python3
"""
NUC Hades Canyon Hardware Monitor Dashboard
A real-time TUI for monitoring CPU, GPU, memory, and system stats.
"""

from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical, Grid
from textual.widgets import Header, Footer, Static, ProgressBar, Sparkline, Label
from textual.reactive import reactive
from textual.timer import Timer
from rich.text import Text
from rich.table import Table
from rich.panel import Panel
from rich.console import Group
from rich.bar import Bar

from hardware import HardwareMonitor


def temp_color(temp: float, warn: float = 80, crit: float = 95) -> str:
    """Return color based on temperature."""
    if temp >= crit:
        return "red bold"
    elif temp >= warn:
        return "yellow"
    return "green"


def usage_color(pct: float) -> str:
    """Return color based on usage percentage."""
    if pct >= 90:
        return "red bold"
    elif pct >= 70:
        return "yellow"
    return "green"


def format_bytes(b: int) -> str:
    """Format bytes as human readable."""
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if abs(b) < 1024:
            return f"{b:.1f}{unit}"
        b /= 1024
    return f"{b:.1f}PB"


def format_uptime(seconds: float) -> str:
    """Format uptime as human readable."""
    days, remainder = divmod(int(seconds), 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, secs = divmod(remainder, 60)
    if days:
        return f"{days}d {hours}h {minutes}m"
    elif hours:
        return f"{hours}h {minutes}m {secs}s"
    else:
        return f"{minutes}m {secs}s"


class CPUWidget(Static):
    """CPU monitoring widget."""

    def __init__(self, monitor: HardwareMonitor, **kwargs):
        super().__init__(**kwargs)
        self.monitor = monitor
        self._history = {
            "usage": [],
            "temp": [],
            "power": [],
        }

    def compose(self) -> ComposeResult:
        yield Static(id="cpu-content")

    def update_display(self):
        cpu = self.monitor.cpu

        # Build table
        table = Table(show_header=False, box=None, padding=(0, 1))
        table.add_column("Label", style="bold")
        table.add_column("Value", justify="right")
        table.add_column("Bar", width=20)

        # Package temp
        temp_style = temp_color(cpu.package_temp_c)
        table.add_row(
            "Package",
            Text(f"{cpu.package_temp_c:.0f}C", style=temp_style),
            self._make_bar(cpu.package_temp_c, 100, temp_style)
        )

        # Power
        power_pct = min(100, cpu.package_power_w / 100 * 100)  # Assume 100W TDP
        table.add_row(
            "Power",
            Text(f"{cpu.package_power_w:.1f}W", style="cyan"),
            self._make_bar(power_pct, 100, "cyan")
        )

        # Per-core data
        avg_usage = sum(c.usage_pct for c in cpu.cores) / len(cpu.cores) if cpu.cores else 0
        avg_freq = sum(c.freq_mhz for c in cpu.cores) / len(cpu.cores) if cpu.cores else 0

        usage_style = usage_color(avg_usage)
        table.add_row(
            "Avg Usage",
            Text(f"{avg_usage:.0f}%", style=usage_style),
            self._make_bar(avg_usage, 100, usage_style)
        )

        table.add_row(
            "Avg Freq",
            Text(f"{avg_freq:.0f}MHz", style="blue"),
            ""
        )

        # Core grid
        core_lines = []
        for i in range(0, len(cpu.cores), 2):
            c1 = cpu.cores[i]
            c2 = cpu.cores[i + 1] if i + 1 < len(cpu.cores) else None

            s1 = usage_color(c1.usage_pct)
            line = f"[{s1}]C{c1.core_id}:{c1.usage_pct:3.0f}%[/] "
            if c2:
                s2 = usage_color(c2.usage_pct)
                line += f"[{s2}]C{c2.core_id}:{c2.usage_pct:3.0f}%[/]"
            core_lines.append(line)

        cores_text = "\n".join(core_lines)

        # Combine
        content = Group(table, Text(""), Text.from_markup(cores_text))
        panel = Panel(content, title=f"[bold cyan]CPU[/] - {cpu.model[:40]}", border_style="cyan")

        self.query_one("#cpu-content", Static).update(panel)

        # Update history
        self._history["usage"].append(avg_usage)
        self._history["temp"].append(cpu.package_temp_c)
        self._history["power"].append(cpu.package_power_w)
        for key in self._history:
            if len(self._history[key]) > 60:
                self._history[key] = self._history[key][-60:]

    def _make_bar(self, value: float, max_val: float, style: str) -> Text:
        """Create a simple text bar."""
        width = 20
        filled = int(width * min(value, max_val) / max_val)
        bar = "█" * filled + "░" * (width - filled)
        return Text(bar, style=style)


class AMDGPUWidget(Static):
    """AMD GPU monitoring widget."""

    def __init__(self, monitor: HardwareMonitor, **kwargs):
        super().__init__(**kwargs)
        self.monitor = monitor

    def compose(self) -> ComposeResult:
        yield Static(id="amd-gpu-content")

    def update_display(self):
        gpu = self.monitor.amd_gpu

        table = Table(show_header=False, box=None, padding=(0, 1))
        table.add_column("Label", style="bold")
        table.add_column("Value", justify="right")
        table.add_column("Bar", width=20)

        # GPU Usage
        gpu_style = usage_color(gpu.gpu_busy_pct)
        table.add_row(
            "GPU",
            Text(f"{gpu.gpu_busy_pct}%", style=gpu_style),
            self._make_bar(gpu.gpu_busy_pct, 100, gpu_style)
        )

        # Memory Usage
        mem_style = usage_color(gpu.mem_busy_pct)
        table.add_row(
            "Mem Bus",
            Text(f"{gpu.mem_busy_pct}%", style=mem_style),
            self._make_bar(gpu.mem_busy_pct, 100, mem_style)
        )

        # VRAM
        vram_pct = (gpu.vram_used_mb / gpu.vram_total_mb * 100) if gpu.vram_total_mb else 0
        vram_style = usage_color(vram_pct)
        table.add_row(
            "VRAM",
            Text(f"{gpu.vram_used_mb}/{gpu.vram_total_mb}MB", style=vram_style),
            self._make_bar(vram_pct, 100, vram_style)
        )

        # Temperature
        temp_style = temp_color(gpu.temp_edge_c, warn=70, crit=85)
        table.add_row(
            "Temp",
            Text(f"{gpu.temp_edge_c:.0f}C", style=temp_style),
            self._make_bar(gpu.temp_edge_c, gpu.temp_crit_c if gpu.temp_crit_c else 100, temp_style)
        )

        # Power
        power_pct = (gpu.power_w / gpu.power_cap_w * 100) if gpu.power_cap_w else 0
        table.add_row(
            "Power",
            Text(f"{gpu.power_w:.1f}/{gpu.power_cap_w:.0f}W", style="magenta"),
            self._make_bar(power_pct, 100, "magenta")
        )

        # Clocks
        table.add_row(
            "GPU Clock",
            Text(f"{gpu.sclk_mhz}MHz", style="blue"),
            ""
        )
        table.add_row(
            "Mem Clock",
            Text(f"{gpu.mclk_mhz}MHz", style="blue"),
            ""
        )

        # Voltage
        table.add_row(
            "Voltage",
            Text(f"{gpu.voltage_mv}mV", style="yellow"),
            ""
        )

        # DPM States
        dpm_text = ""
        for idx, mhz, active in gpu.dpm_sclk_states:
            style = "green bold" if active else "dim"
            dpm_text += f"[{style}]{idx}:{mhz}[/] "

        panel = Panel(
            Group(table, Text(""), Text.from_markup(f"DPM: {dpm_text}")),
            title="[bold magenta]AMD Radeon RX Vega M GH[/]",
            border_style="magenta"
        )
        self.query_one("#amd-gpu-content", Static).update(panel)

    def _make_bar(self, value: float, max_val: float, style: str) -> Text:
        width = 20
        filled = int(width * min(value, max_val) / max_val) if max_val else 0
        bar = "█" * filled + "░" * (width - filled)
        return Text(bar, style=style)


class IntelGPUWidget(Static):
    """Intel GPU monitoring widget."""

    def __init__(self, monitor: HardwareMonitor, **kwargs):
        super().__init__(**kwargs)
        self.monitor = monitor

    def compose(self) -> ComposeResult:
        yield Static(id="intel-gpu-content")

    def update_display(self):
        gpu = self.monitor.intel_gpu

        table = Table(show_header=False, box=None, padding=(0, 1))
        table.add_column("Label", style="bold")
        table.add_column("Value", justify="right")

        freq_pct = (gpu.actual_freq_mhz / gpu.max_freq_mhz * 100) if gpu.max_freq_mhz else 0

        table.add_row("Actual Freq", Text(f"{gpu.actual_freq_mhz}MHz", style="cyan"))
        table.add_row("Requested", Text(f"{gpu.req_freq_mhz}MHz", style="blue"))
        table.add_row("Min/Max", Text(f"{gpu.min_freq_mhz}/{gpu.max_freq_mhz}MHz", style="dim"))
        table.add_row("Boost", Text(f"{gpu.boost_freq_mhz}MHz", style="green"))

        panel = Panel(table, title="[bold blue]Intel HD Graphics 630[/]", border_style="blue")
        self.query_one("#intel-gpu-content", Static).update(panel)


class MemoryWidget(Static):
    """Memory monitoring widget."""

    def __init__(self, monitor: HardwareMonitor, **kwargs):
        super().__init__(**kwargs)
        self.monitor = monitor

    def compose(self) -> ComposeResult:
        yield Static(id="memory-content")

    def update_display(self):
        mem = self.monitor.memory

        table = Table(show_header=False, box=None, padding=(0, 1))
        table.add_column("Label", style="bold")
        table.add_column("Value", justify="right")
        table.add_column("Bar", width=20)

        # RAM
        used_pct = (mem.used_mb / mem.total_mb * 100) if mem.total_mb else 0
        ram_style = usage_color(used_pct)
        table.add_row(
            "RAM",
            Text(f"{mem.used_mb}/{mem.total_mb}MB", style=ram_style),
            self._make_bar(used_pct, 100, ram_style)
        )

        # Buffers/Cache
        cache_pct = ((mem.buffers_mb + mem.cached_mb) / mem.total_mb * 100) if mem.total_mb else 0
        table.add_row(
            "Cache",
            Text(f"{mem.buffers_mb + mem.cached_mb}MB", style="cyan"),
            self._make_bar(cache_pct, 100, "cyan")
        )

        # Swap
        if mem.swap_total_mb:
            swap_pct = (mem.swap_used_mb / mem.swap_total_mb * 100)
            swap_style = usage_color(swap_pct)
            table.add_row(
                "Swap",
                Text(f"{mem.swap_used_mb}/{mem.swap_total_mb}MB", style=swap_style),
                self._make_bar(swap_pct, 100, swap_style)
            )

        panel = Panel(table, title="[bold green]Memory[/]", border_style="green")
        self.query_one("#memory-content", Static).update(panel)

    def _make_bar(self, value: float, max_val: float, style: str) -> Text:
        width = 20
        filled = int(width * min(value, max_val) / max_val) if max_val else 0
        bar = "█" * filled + "░" * (width - filled)
        return Text(bar, style=style)


class SystemWidget(Static):
    """System info monitoring widget."""

    def __init__(self, monitor: HardwareMonitor, **kwargs):
        super().__init__(**kwargs)
        self.monitor = monitor

    def compose(self) -> ComposeResult:
        yield Static(id="system-content")

    def update_display(self):
        sys = self.monitor.system
        nvme = self.monitor.nvme

        table = Table(show_header=False, box=None, padding=(0, 1))
        table.add_column("Label", style="bold")
        table.add_column("Value", justify="right")

        # Temperatures
        pch_style = temp_color(sys.pch_temp_c, warn=60, crit=80)
        table.add_row("PCH Temp", Text(f"{sys.pch_temp_c:.0f}C", style=pch_style))

        wifi_style = temp_color(sys.wifi_temp_c, warn=60, crit=80)
        table.add_row("WiFi Temp", Text(f"{sys.wifi_temp_c:.0f}C", style=wifi_style))

        nvme_style = temp_color(nvme.temp_c, warn=60, crit=80)
        table.add_row("NVMe Temp", Text(f"{nvme.temp_c:.0f}C", style=nvme_style))

        # Load average
        table.add_row(
            "Load Avg",
            Text(f"{sys.load_avg[0]:.1f} {sys.load_avg[1]:.1f} {sys.load_avg[2]:.1f}", style="yellow")
        )

        # Uptime
        table.add_row("Uptime", Text(format_uptime(sys.uptime_sec), style="cyan"))

        panel = Panel(table, title="[bold yellow]System[/]", border_style="yellow")
        self.query_one("#system-content", Static).update(panel)


class NetworkWidget(Static):
    """Network monitoring widget."""

    def __init__(self, monitor: HardwareMonitor, **kwargs):
        super().__init__(**kwargs)
        self.monitor = monitor

    def compose(self) -> ComposeResult:
        yield Static(id="network-content")

    def update_display(self):
        table = Table(show_header=True, box=None, padding=(0, 1))
        table.add_column("Interface", style="bold")
        table.add_column("RX", justify="right")
        table.add_column("TX", justify="right")
        table.add_column("RX Rate", justify="right")
        table.add_column("TX Rate", justify="right")

        for name, iface in sorted(self.monitor.network.items()):
            table.add_row(
                name,
                format_bytes(iface.rx_bytes),
                format_bytes(iface.tx_bytes),
                f"{iface.rx_rate_mbps:.1f}Mbps",
                f"{iface.tx_rate_mbps:.1f}Mbps",
            )

        panel = Panel(table, title="[bold white]Network[/]", border_style="white")
        self.query_one("#network-content", Static).update(panel)


class DiskIOWidget(Static):
    """Disk I/O monitoring widget."""

    def __init__(self, monitor: HardwareMonitor, **kwargs):
        super().__init__(**kwargs)
        self.monitor = monitor

    def compose(self) -> ComposeResult:
        yield Static(id="diskio-content")

    def update_display(self):
        table = Table(show_header=True, box=None, padding=(0, 1))
        table.add_column("Device", style="bold")
        table.add_column("Read", justify="right")
        table.add_column("Write", justify="right")

        for device, dio in sorted(self.monitor.disk_io.items()):
            table.add_row(
                device,
                f"{dio.read_rate_mbps:.1f}MB/s",
                f"{dio.write_rate_mbps:.1f}MB/s",
            )

        panel = Panel(table, title="[bold white]Disk I/O[/]", border_style="white")
        self.query_one("#diskio-content", Static).update(panel)


class NUCMonitorApp(App):
    """Main TUI application for NUC hardware monitoring."""

    CSS = """
    Screen {
        layout: grid;
        grid-size: 2 4;
        grid-gutter: 1;
        padding: 1;
    }

    #cpu-widget {
        column-span: 1;
        row-span: 2;
    }

    #amd-gpu-widget {
        column-span: 1;
        row-span: 2;
    }

    #intel-gpu-widget {
        column-span: 1;
    }

    #memory-widget {
        column-span: 1;
    }

    #system-widget {
        column-span: 1;
    }

    #network-widget {
        column-span: 1;
    }

    Static {
        height: auto;
    }
    """

    BINDINGS = [
        ("q", "quit", "Quit"),
        ("r", "refresh", "Refresh"),
    ]

    def __init__(self):
        super().__init__()
        self.monitor = HardwareMonitor()
        self.update_timer: Timer | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield CPUWidget(self.monitor, id="cpu-widget")
        yield AMDGPUWidget(self.monitor, id="amd-gpu-widget")
        yield IntelGPUWidget(self.monitor, id="intel-gpu-widget")
        yield MemoryWidget(self.monitor, id="memory-widget")
        yield SystemWidget(self.monitor, id="system-widget")
        yield NetworkWidget(self.monitor, id="network-widget")
        yield Footer()

    def on_mount(self):
        """Start the update timer when app mounts."""
        self.title = "NUC Hades Canyon Monitor"
        self.sub_title = "Intel i7-8809G + AMD Vega M GH"
        self.update_timer = self.set_interval(1.0, self.update_all)
        self.update_all()

    def update_all(self):
        """Update all monitoring data and widgets."""
        self.monitor.update_all()

        self.query_one("#cpu-widget", CPUWidget).update_display()
        self.query_one("#amd-gpu-widget", AMDGPUWidget).update_display()
        self.query_one("#intel-gpu-widget", IntelGPUWidget).update_display()
        self.query_one("#memory-widget", MemoryWidget).update_display()
        self.query_one("#system-widget", SystemWidget).update_display()
        self.query_one("#network-widget", NetworkWidget).update_display()

    def action_refresh(self):
        """Manual refresh."""
        self.update_all()


if __name__ == "__main__":
    app = NUCMonitorApp()
    app.run()
