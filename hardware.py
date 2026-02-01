#!/usr/bin/env python3
"""
Hardware monitoring module for Intel NUC Hades Canyon (NUC8i7HVK)
Reads from sysfs, hwmon, debugfs, and procfs interfaces.
"""

import os
import re
import glob
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Tuple
import time


def read_sysfs(path: str, default: str = "") -> str:
    """Read a sysfs file, return default if not accessible."""
    try:
        with open(path, 'r') as f:
            return f.read().strip()
    except (IOError, PermissionError):
        return default


def read_sysfs_int(path: str, default: int = 0) -> int:
    """Read an integer from sysfs."""
    try:
        return int(read_sysfs(path, str(default)))
    except ValueError:
        return default


def read_sysfs_float(path: str, default: float = 0.0) -> float:
    """Read a float from sysfs."""
    try:
        return float(read_sysfs(path, str(default)))
    except ValueError:
        return default


@dataclass
class CPUCore:
    """Per-core CPU data."""
    core_id: int
    temp_c: float = 0.0
    freq_mhz: int = 0
    usage_pct: float = 0.0


@dataclass
class CPUData:
    """CPU monitoring data."""
    model: str = ""
    package_temp_c: float = 0.0
    cores: List[CPUCore] = field(default_factory=list)
    # RAPL power data
    package_power_w: float = 0.0
    core_power_w: float = 0.0
    uncore_power_w: float = 0.0
    # P-State
    turbo_enabled: bool = True
    governor: str = ""
    # Usage tracking
    _last_idle: List[int] = field(default_factory=list)
    _last_total: List[int] = field(default_factory=list)
    _last_rapl_energy: Dict[str, Tuple[int, float]] = field(default_factory=dict)


@dataclass
class AMDGPUData:
    """AMD Radeon RX Vega M GH monitoring data."""
    name: str = "AMD Radeon RX Vega M GH"
    gpu_busy_pct: int = 0
    mem_busy_pct: int = 0
    vram_total_mb: int = 0
    vram_used_mb: int = 0
    gtt_total_mb: int = 0
    gtt_used_mb: int = 0
    temp_edge_c: float = 0.0
    temp_crit_c: float = 0.0
    power_w: float = 0.0
    power_cap_w: float = 0.0
    voltage_mv: int = 0
    sclk_mhz: int = 0  # GPU clock
    mclk_mhz: int = 0  # Memory clock
    pcie_speed: str = ""
    pcie_width: int = 0
    vbios: str = ""
    power_state: str = ""
    dpm_sclk_states: List[Tuple[int, int, bool]] = field(default_factory=list)  # (idx, mhz, active)
    dpm_mclk_states: List[Tuple[int, int, bool]] = field(default_factory=list)


@dataclass
class IntelGPUData:
    """Intel HD Graphics 630 monitoring data."""
    name: str = "Intel HD Graphics 630"
    actual_freq_mhz: int = 0
    req_freq_mhz: int = 0
    min_freq_mhz: int = 0
    max_freq_mhz: int = 0
    boost_freq_mhz: int = 0
    idle_freq_mhz: int = 0
    render_busy_pct: float = 0.0


@dataclass
class NVMeData:
    """NVMe drive monitoring data."""
    device: str = ""
    model: str = ""
    temp_c: float = 0.0
    temp_crit_c: float = 0.0
    temp_warning_c: float = 0.0


@dataclass
class NetworkInterface:
    """Network interface statistics."""
    name: str = ""
    rx_bytes: int = 0
    tx_bytes: int = 0
    rx_packets: int = 0
    tx_packets: int = 0
    rx_errors: int = 0
    tx_errors: int = 0
    # Rates (calculated)
    rx_rate_mbps: float = 0.0
    tx_rate_mbps: float = 0.0


@dataclass
class MemoryData:
    """System memory data."""
    total_mb: int = 0
    free_mb: int = 0
    available_mb: int = 0
    buffers_mb: int = 0
    cached_mb: int = 0
    used_mb: int = 0
    swap_total_mb: int = 0
    swap_free_mb: int = 0
    swap_used_mb: int = 0


@dataclass
class DiskIOData:
    """Disk I/O statistics."""
    device: str = ""
    reads_completed: int = 0
    writes_completed: int = 0
    sectors_read: int = 0
    sectors_written: int = 0
    read_rate_mbps: float = 0.0
    write_rate_mbps: float = 0.0


@dataclass
class SystemData:
    """Overall system monitoring data."""
    pch_temp_c: float = 0.0
    acpi_temps: List[float] = field(default_factory=list)
    wifi_temp_c: float = 0.0
    uptime_sec: float = 0.0
    load_avg: Tuple[float, float, float] = (0.0, 0.0, 0.0)


class HardwareMonitor:
    """Main hardware monitoring class for Intel NUC Hades Canyon."""

    # Paths
    HWMON_PATH = "/sys/class/hwmon"
    THERMAL_PATH = "/sys/class/thermal"
    DRM_PATH = "/sys/class/drm"
    POWERCAP_PATH = "/sys/class/powercap/intel-rapl"
    CPU_PATH = "/sys/devices/system/cpu"
    DEBUGFS_I915 = "/sys/kernel/debug/dri/1"

    def __init__(self):
        self.cpu = CPUData()
        self.amd_gpu = AMDGPUData()
        self.intel_gpu = IntelGPUData()
        self.nvme = NVMeData()
        self.memory = MemoryData()
        self.system = SystemData()
        self.network: Dict[str, NetworkInterface] = {}
        self.disk_io: Dict[str, DiskIOData] = {}

        # Previous values for rate calculations
        self._prev_net: Dict[str, Tuple[int, int, float]] = {}
        self._prev_disk: Dict[str, Tuple[int, int, float]] = {}

        # Discover hardware paths
        self._discover_hwmon()
        self._discover_gpu_paths()
        self._init_cpu_info()

    def _discover_hwmon(self):
        """Discover hwmon device paths."""
        self.hwmon_paths = {}
        for hwmon_dir in glob.glob(f"{self.HWMON_PATH}/hwmon*"):
            name = read_sysfs(f"{hwmon_dir}/name")
            self.hwmon_paths[name] = hwmon_dir

    def _discover_gpu_paths(self):
        """Discover GPU sysfs paths."""
        # AMD GPU is typically card2 on Hades Canyon (Intel iGPU is card1)
        for card in ["card1", "card2"]:
            card_path = f"{self.DRM_PATH}/{card}/device"
            driver = os.path.basename(os.readlink(f"{card_path}/driver")) if os.path.exists(f"{card_path}/driver") else ""
            if driver == "amdgpu":
                self.amd_gpu_path = card_path
            elif driver == "i915":
                self.intel_gpu_path = card_path

    def _init_cpu_info(self):
        """Initialize CPU information."""
        # Read CPU model
        try:
            with open("/proc/cpuinfo", 'r') as f:
                for line in f:
                    if line.startswith("model name"):
                        self.cpu.model = line.split(":")[1].strip()
                        break
        except IOError:
            pass

        # Initialize per-core data
        num_cores = os.cpu_count() or 8
        self.cpu.cores = [CPUCore(core_id=i) for i in range(num_cores)]
        self.cpu._last_idle = [0] * num_cores
        self.cpu._last_total = [0] * num_cores

    def update_cpu(self):
        """Update CPU monitoring data."""
        # Temperature from coretemp
        if "coretemp" in self.hwmon_paths:
            hwmon = self.hwmon_paths["coretemp"]
            # Package temp is usually temp1
            self.cpu.package_temp_c = read_sysfs_int(f"{hwmon}/temp1_input", 0) / 1000.0
            # Per-core temps (temp2-temp5 typically)
            for i, core in enumerate(self.cpu.cores[:4]):  # 4 physical cores
                temp = read_sysfs_int(f"{hwmon}/temp{i+2}_input", 0)
                core.temp_c = temp / 1000.0 if temp else self.cpu.package_temp_c

        # Per-core frequencies
        for i, core in enumerate(self.cpu.cores):
            freq = read_sysfs_int(f"{self.CPU_PATH}/cpu{i}/cpufreq/scaling_cur_freq", 0)
            core.freq_mhz = freq // 1000

        # CPU usage from /proc/stat
        try:
            with open("/proc/stat", 'r') as f:
                lines = f.readlines()
            for line in lines:
                if line.startswith("cpu") and line[3].isdigit():
                    parts = line.split()
                    cpu_num = int(parts[0][3:])
                    if cpu_num < len(self.cpu.cores):
                        # user, nice, system, idle, iowait, irq, softirq
                        values = [int(x) for x in parts[1:8]]
                        idle = values[3] + values[4]
                        total = sum(values)

                        prev_idle = self.cpu._last_idle[cpu_num]
                        prev_total = self.cpu._last_total[cpu_num]

                        if prev_total > 0:
                            delta_idle = idle - prev_idle
                            delta_total = total - prev_total
                            if delta_total > 0:
                                self.cpu.cores[cpu_num].usage_pct = 100.0 * (1 - delta_idle / delta_total)

                        self.cpu._last_idle[cpu_num] = idle
                        self.cpu._last_total[cpu_num] = total
        except IOError:
            pass

        # RAPL power consumption
        self._update_rapl_power()

        # P-State info
        pstate_path = f"{self.CPU_PATH}/intel_pstate"
        self.cpu.turbo_enabled = read_sysfs(f"{pstate_path}/no_turbo", "0") == "0"
        self.cpu.governor = read_sysfs(f"{self.CPU_PATH}/cpu0/cpufreq/scaling_governor", "unknown")

    def _update_rapl_power(self):
        """Update RAPL power measurements."""
        if not os.path.exists(self.POWERCAP_PATH):
            return

        now = time.time()

        # Package power (intel-rapl:0)
        pkg_path = f"{self.POWERCAP_PATH}/intel-rapl:0"
        if os.path.exists(pkg_path):
            energy = read_sysfs_int(f"{pkg_path}/energy_uj", 0)
            if "pkg" in self.cpu._last_rapl_energy:
                prev_energy, prev_time = self.cpu._last_rapl_energy["pkg"]
                delta_time = now - prev_time
                if delta_time > 0:
                    # Handle counter wraparound
                    max_energy = read_sysfs_int(f"{pkg_path}/max_energy_range_uj", 0)
                    delta_energy = energy - prev_energy
                    if delta_energy < 0 and max_energy > 0:
                        delta_energy += max_energy
                    self.cpu.package_power_w = (delta_energy / 1_000_000) / delta_time
            self.cpu._last_rapl_energy["pkg"] = (energy, now)

        # Core power (intel-rapl:0:0)
        core_path = f"{self.POWERCAP_PATH}/intel-rapl:0/intel-rapl:0:0"
        if os.path.exists(core_path):
            name = read_sysfs(f"{core_path}/name")
            if name == "core":
                energy = read_sysfs_int(f"{core_path}/energy_uj", 0)
                if "core" in self.cpu._last_rapl_energy:
                    prev_energy, prev_time = self.cpu._last_rapl_energy["core"]
                    delta_time = now - prev_time
                    if delta_time > 0:
                        delta_energy = energy - prev_energy
                        if delta_energy < 0:
                            delta_energy += read_sysfs_int(f"{core_path}/max_energy_range_uj", 0)
                        self.cpu.core_power_w = (delta_energy / 1_000_000) / delta_time
                self.cpu._last_rapl_energy["core"] = (energy, now)

    def update_amd_gpu(self):
        """Update AMD GPU monitoring data."""
        if not hasattr(self, 'amd_gpu_path'):
            return

        path = self.amd_gpu_path

        # Utilization
        self.amd_gpu.gpu_busy_pct = read_sysfs_int(f"{path}/gpu_busy_percent", 0)
        self.amd_gpu.mem_busy_pct = read_sysfs_int(f"{path}/mem_busy_percent", 0)

        # VRAM
        self.amd_gpu.vram_total_mb = read_sysfs_int(f"{path}/mem_info_vram_total", 0) // (1024 * 1024)
        self.amd_gpu.vram_used_mb = read_sysfs_int(f"{path}/mem_info_vram_used", 0) // (1024 * 1024)
        self.amd_gpu.gtt_total_mb = read_sysfs_int(f"{path}/mem_info_gtt_total", 0) // (1024 * 1024)
        self.amd_gpu.gtt_used_mb = read_sysfs_int(f"{path}/mem_info_gtt_used", 0) // (1024 * 1024)

        # Power state
        self.amd_gpu.power_state = read_sysfs(f"{path}/power_state", "unknown")

        # VBIOS version
        self.amd_gpu.vbios = read_sysfs(f"{path}/vbios_version", "")

        # PCIe info
        self.amd_gpu.pcie_speed = read_sysfs(f"{path}/current_link_speed", "")
        self.amd_gpu.pcie_width = read_sysfs_int(f"{path}/current_link_width", 0)

        # DPM clock states
        self._parse_dpm_states(path)

        # hwmon data (temp, power, voltage, clocks)
        if "amdgpu" in self.hwmon_paths:
            hwmon = self.hwmon_paths["amdgpu"]
            self.amd_gpu.temp_edge_c = read_sysfs_int(f"{hwmon}/temp1_input", 0) / 1000.0
            self.amd_gpu.temp_crit_c = read_sysfs_int(f"{hwmon}/temp1_crit", 0) / 1000.0
            self.amd_gpu.power_w = read_sysfs_int(f"{hwmon}/power1_input", 0) / 1_000_000.0
            self.amd_gpu.power_cap_w = read_sysfs_int(f"{hwmon}/power1_cap", 0) / 1_000_000.0
            self.amd_gpu.voltage_mv = read_sysfs_int(f"{hwmon}/in0_input", 0)
            self.amd_gpu.sclk_mhz = read_sysfs_int(f"{hwmon}/freq1_input", 0) // 1_000_000
            self.amd_gpu.mclk_mhz = read_sysfs_int(f"{hwmon}/freq2_input", 0) // 1_000_000

    def _parse_dpm_states(self, path: str):
        """Parse DPM clock states."""
        # GPU clock states
        sclk_data = read_sysfs(f"{path}/pp_dpm_sclk")
        self.amd_gpu.dpm_sclk_states = []
        for line in sclk_data.split('\n'):
            match = re.match(r'(\d+):\s*(\d+)Mhz\s*(\*)?', line)
            if match:
                idx, mhz, active = int(match.group(1)), int(match.group(2)), bool(match.group(3))
                self.amd_gpu.dpm_sclk_states.append((idx, mhz, active))

        # Memory clock states
        mclk_data = read_sysfs(f"{path}/pp_dpm_mclk")
        self.amd_gpu.dpm_mclk_states = []
        for line in mclk_data.split('\n'):
            match = re.match(r'(\d+):\s*(\d+)Mhz\s*(\*)?', line)
            if match:
                idx, mhz, active = int(match.group(1)), int(match.group(2)), bool(match.group(3))
                self.amd_gpu.dpm_mclk_states.append((idx, mhz, active))

    def update_intel_gpu(self):
        """Update Intel GPU monitoring data."""
        # Try reading from debugfs (requires root)
        freq_info_path = f"{self.DEBUGFS_I915}/i915_frequency_info"
        freq_data = read_sysfs(freq_info_path)

        if freq_data:
            for line in freq_data.split('\n'):
                if "Actual freq:" in line:
                    match = re.search(r'(\d+)\s*MHz', line)
                    if match:
                        self.intel_gpu.actual_freq_mhz = int(match.group(1))
                elif "Current freq:" in line:
                    match = re.search(r'(\d+)\s*MHz', line)
                    if match:
                        self.intel_gpu.req_freq_mhz = int(match.group(1))
                elif "Min freq:" in line:
                    match = re.search(r'(\d+)\s*MHz', line)
                    if match:
                        self.intel_gpu.min_freq_mhz = int(match.group(1))
                elif "Max freq:" in line:
                    match = re.search(r'(\d+)\s*MHz', line)
                    if match:
                        self.intel_gpu.max_freq_mhz = int(match.group(1))
                elif "Boost freq:" in line:
                    match = re.search(r'(\d+)\s*MHz', line)
                    if match:
                        self.intel_gpu.boost_freq_mhz = int(match.group(1))
                elif "Idle freq:" in line:
                    match = re.search(r'(\d+)\s*MHz', line)
                    if match:
                        self.intel_gpu.idle_freq_mhz = int(match.group(1))

    def update_nvme(self):
        """Update NVMe drive monitoring data."""
        if "nvme" in self.hwmon_paths:
            hwmon = self.hwmon_paths["nvme"]
            self.nvme.temp_c = read_sysfs_int(f"{hwmon}/temp1_input", 0) / 1000.0
            self.nvme.temp_crit_c = read_sysfs_int(f"{hwmon}/temp1_crit", 0) / 1000.0
            self.nvme.temp_warning_c = read_sysfs_int(f"{hwmon}/temp1_max", 0) / 1000.0
            self.nvme.device = "nvme0n1"

    def update_memory(self):
        """Update memory statistics."""
        try:
            with open("/proc/meminfo", 'r') as f:
                meminfo = {}
                for line in f:
                    parts = line.split()
                    if len(parts) >= 2:
                        key = parts[0].rstrip(':')
                        value = int(parts[1])
                        meminfo[key] = value

            self.memory.total_mb = meminfo.get("MemTotal", 0) // 1024
            self.memory.free_mb = meminfo.get("MemFree", 0) // 1024
            self.memory.available_mb = meminfo.get("MemAvailable", 0) // 1024
            self.memory.buffers_mb = meminfo.get("Buffers", 0) // 1024
            self.memory.cached_mb = meminfo.get("Cached", 0) // 1024
            self.memory.used_mb = self.memory.total_mb - self.memory.available_mb
            self.memory.swap_total_mb = meminfo.get("SwapTotal", 0) // 1024
            self.memory.swap_free_mb = meminfo.get("SwapFree", 0) // 1024
            self.memory.swap_used_mb = self.memory.swap_total_mb - self.memory.swap_free_mb
        except IOError:
            pass

    def update_network(self):
        """Update network interface statistics."""
        now = time.time()
        try:
            with open("/proc/net/dev", 'r') as f:
                lines = f.readlines()[2:]  # Skip header

            for line in lines:
                parts = line.split()
                if len(parts) >= 17:
                    name = parts[0].rstrip(':')
                    if name in ('lo', 'docker0') or name.startswith('veth') or name.startswith('br-'):
                        continue

                    rx_bytes = int(parts[1])
                    rx_packets = int(parts[2])
                    rx_errors = int(parts[3])
                    tx_bytes = int(parts[9])
                    tx_packets = int(parts[10])
                    tx_errors = int(parts[11])

                    if name not in self.network:
                        self.network[name] = NetworkInterface(name=name)

                    iface = self.network[name]

                    # Calculate rates
                    if name in self._prev_net:
                        prev_rx, prev_tx, prev_time = self._prev_net[name]
                        delta_time = now - prev_time
                        if delta_time > 0:
                            iface.rx_rate_mbps = (rx_bytes - prev_rx) * 8 / delta_time / 1_000_000
                            iface.tx_rate_mbps = (tx_bytes - prev_tx) * 8 / delta_time / 1_000_000

                    self._prev_net[name] = (rx_bytes, tx_bytes, now)

                    iface.rx_bytes = rx_bytes
                    iface.tx_bytes = tx_bytes
                    iface.rx_packets = rx_packets
                    iface.tx_packets = tx_packets
                    iface.rx_errors = rx_errors
                    iface.tx_errors = tx_errors
        except IOError:
            pass

    def update_disk_io(self):
        """Update disk I/O statistics."""
        now = time.time()
        try:
            with open("/proc/diskstats", 'r') as f:
                for line in f:
                    parts = line.split()
                    if len(parts) >= 14:
                        device = parts[2]
                        if not (device.startswith("nvme") or device.startswith("sd")):
                            continue
                        # Skip partitions
                        if re.search(r'p?\d+$', device) and not device.startswith("nvme0n1p"):
                            if device != "nvme0n1":
                                continue

                        if device not in self.disk_io:
                            self.disk_io[device] = DiskIOData(device=device)

                        dio = self.disk_io[device]
                        reads = int(parts[3])
                        sectors_read = int(parts[5])
                        writes = int(parts[7])
                        sectors_written = int(parts[9])

                        # Calculate rates (sectors are typically 512 bytes)
                        if device in self._prev_disk:
                            prev_sr, prev_sw, prev_time = self._prev_disk[device]
                            delta_time = now - prev_time
                            if delta_time > 0:
                                dio.read_rate_mbps = (sectors_read - prev_sr) * 512 / delta_time / 1_000_000
                                dio.write_rate_mbps = (sectors_written - prev_sw) * 512 / delta_time / 1_000_000

                        self._prev_disk[device] = (sectors_read, sectors_written, now)

                        dio.reads_completed = reads
                        dio.writes_completed = writes
                        dio.sectors_read = sectors_read
                        dio.sectors_written = sectors_written
        except IOError:
            pass

    def update_system(self):
        """Update system-wide data."""
        # PCH temperature
        if "pch_skylake" in self.hwmon_paths:
            hwmon = self.hwmon_paths["pch_skylake"]
            self.system.pch_temp_c = read_sysfs_int(f"{hwmon}/temp1_input", 0) / 1000.0

        # WiFi temperature
        if "iwlwifi_1" in self.hwmon_paths:
            hwmon = self.hwmon_paths["iwlwifi_1"]
            self.system.wifi_temp_c = read_sysfs_int(f"{hwmon}/temp1_input", 0) / 1000.0

        # ACPI temperatures
        if "acpitz" in self.hwmon_paths:
            hwmon = self.hwmon_paths["acpitz"]
            self.system.acpi_temps = []
            for i in range(1, 5):
                temp = read_sysfs_int(f"{hwmon}/temp{i}_input", 0)
                if temp:
                    self.system.acpi_temps.append(temp / 1000.0)

        # Uptime
        try:
            with open("/proc/uptime", 'r') as f:
                self.system.uptime_sec = float(f.read().split()[0])
        except IOError:
            pass

        # Load average
        try:
            with open("/proc/loadavg", 'r') as f:
                parts = f.read().split()
                self.system.load_avg = (float(parts[0]), float(parts[1]), float(parts[2]))
        except IOError:
            pass

    def update_all(self):
        """Update all monitoring data."""
        self.update_cpu()
        self.update_amd_gpu()
        self.update_intel_gpu()
        self.update_nvme()
        self.update_memory()
        self.update_network()
        self.update_disk_io()
        self.update_system()


if __name__ == "__main__":
    # Test the hardware monitor
    monitor = HardwareMonitor()

    import time
    for _ in range(3):
        monitor.update_all()

        print(f"\n=== CPU: {monitor.cpu.model} ===")
        print(f"Package Temp: {monitor.cpu.package_temp_c:.1f}C")
        print(f"Package Power: {monitor.cpu.package_power_w:.1f}W")
        for core in monitor.cpu.cores:
            print(f"  Core {core.core_id}: {core.freq_mhz}MHz, {core.temp_c:.1f}C, {core.usage_pct:.1f}%")

        print(f"\n=== {monitor.amd_gpu.name} ===")
        print(f"GPU: {monitor.amd_gpu.gpu_busy_pct}% busy, {monitor.amd_gpu.sclk_mhz}MHz")
        print(f"VRAM: {monitor.amd_gpu.vram_used_mb}/{monitor.amd_gpu.vram_total_mb}MB")
        print(f"Temp: {monitor.amd_gpu.temp_edge_c:.1f}C, Power: {monitor.amd_gpu.power_w:.1f}W/{monitor.amd_gpu.power_cap_w:.0f}W")

        print(f"\n=== {monitor.intel_gpu.name} ===")
        print(f"Freq: {monitor.intel_gpu.actual_freq_mhz}MHz (min:{monitor.intel_gpu.min_freq_mhz}, max:{monitor.intel_gpu.max_freq_mhz})")

        print(f"\n=== Memory ===")
        print(f"Used: {monitor.memory.used_mb}/{monitor.memory.total_mb}MB ({100*monitor.memory.used_mb/monitor.memory.total_mb:.1f}%)")

        print(f"\n=== NVMe ===")
        print(f"Temp: {monitor.nvme.temp_c:.1f}C")

        print(f"\n=== System ===")
        print(f"PCH Temp: {monitor.system.pch_temp_c:.1f}C, WiFi: {monitor.system.wifi_temp_c:.1f}C")
        print(f"Load: {monitor.system.load_avg}")

        time.sleep(1)
