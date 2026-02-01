# NUC Hades Canyon Hardware Monitor

A comprehensive hardware monitoring application for the Intel NUC8i7HVK (Hades Canyon), featuring the unique Intel i7-8809G CPU with integrated AMD Radeon RX Vega M GH GPU.

## Hardware Overview

| Component | Details |
|-----------|---------|
| CPU | Intel Core i7-8809G @ 3.10GHz (4 cores, 8 threads) |
| Integrated GPU | Intel HD Graphics 630 |
| Discrete GPU | AMD Radeon RX Vega M GH (4GB HBM2) |
| Chipset | Intel HM175 (PCH) |
| Memory | 64GB DDR4 |

## Monitoring Interfaces

### CPU (coretemp, intel_pstate, RAPL)
- Package and per-core temperatures via coretemp hwmon
- Per-core frequencies via cpufreq sysfs
- Package and core power via Intel RAPL powercap
- P-State governor and turbo status

### AMD GPU (amdgpu)
- GPU and memory utilization percentage
- VRAM and GTT memory usage
- Edge temperature and critical threshold
- Power draw and power cap (75W TDP)
- GPU/memory clock frequencies
- DPM (Dynamic Power Management) states
- PCIe link speed and width
- Voltage monitoring

### Intel GPU (i915)
- Actual and requested frequencies
- Min/max/boost frequency limits
- (Requires root for full debugfs access)

### System
- PCH temperature (pch_skylake)
- WiFi adapter temperature (iwlwifi)
- NVMe drive temperatures
- ACPI thermal zones
- Memory usage (RAM/swap)
- Network interface statistics
- Disk I/O rates
- Load average and uptime

### Thermal/Fan Control
- 5 fan cooling devices via ACPI
- Multiple thermal zones with trip points
- EC-managed fan curves (BIOS configurable)

## Installation

```bash
cd /home/jresp/nuc-monitor
source venv/bin/activate
```

The virtual environment includes:
- `rich` - Terminal formatting
- `textual` - TUI framework
- `psutil` - System utilities

System tools:
- `intel-gpu-tools` - Intel GPU monitoring
- `nvtop` - Multi-GPU process monitor
- `lm-sensors` - Hardware sensor reading

## Usage

### TUI Dashboard
```bash
./run.sh tui
# or
sudo ./run.sh tui  # For full sensor access
```

### CLI Monitor
```bash
./run.sh cli
./run.sh cli -i 0.5  # 500ms update interval
./run.sh cli -o      # One-shot output
```

### Test Hardware Module
```bash
./run.sh test
```

### EC Explorer
```bash
python ec_explorer.py
```

## File Structure

```
nuc-monitor/
├── hardware.py      # Core hardware monitoring module
├── dashboard.py     # Textual TUI dashboard
├── monitor_cli.py   # Compact CLI monitor
├── ec_explorer.py   # EC/thermal zone explorer
├── run.sh           # Launcher script
└── venv/            # Python virtual environment
```

## Sysfs Paths Reference

### Hwmon Sensors
- `/sys/class/hwmon/hwmon*/` - Hardware monitoring devices
  - `coretemp` - CPU temperatures
  - `amdgpu` - AMD GPU sensors
  - `pch_skylake` - PCH temperature
  - `nvme` - NVMe temperatures
  - `iwlwifi_1` - WiFi temperature

### GPU Interfaces
- `/sys/class/drm/card1/device/` - Intel i915
- `/sys/class/drm/card2/device/` - AMD amdgpu
  - `gpu_busy_percent` - GPU utilization
  - `mem_busy_percent` - Memory bus utilization
  - `mem_info_vram_*` - VRAM usage
  - `pp_dpm_sclk` - GPU clock states
  - `pp_dpm_mclk` - Memory clock states

### Power Management
- `/sys/class/powercap/intel-rapl/` - CPU power domains
- `/sys/devices/system/cpu/intel_pstate/` - P-State control
- `/sys/devices/system/cpu/cpu*/cpufreq/` - Per-CPU frequency

### Thermal Control
- `/sys/class/thermal/thermal_zone*/` - Thermal zones
- `/sys/class/thermal/cooling_device*/` - Cooling devices (fans)

## Notes

### Running as Root
Some sensors require root access:
- Intel RAPL power readings (kernel 5.10+)
- Intel GPU debugfs interfaces
- EC memory access

### AMD GPU Overdrive
To enable advanced GPU features:
```bash
# Add to kernel cmdline
amdgpu.ppfeaturemask=0xffffffff
```

### Fan Control
Fans are managed by the EC via ACPI. To change behavior:
1. Enter BIOS (F2 during boot)
2. Navigate to Cooling
3. Select profile: Quiet, Balanced, Cool, or Custom

## Resources

- [Linux Kernel hwmon documentation](https://docs.kernel.org/hwmon/)
- [AMDGPU thermal documentation](https://docs.kernel.org/gpu/amdgpu/thermal.html)
- [Intel i915 driver documentation](https://docs.kernel.org/gpu/i915.html)
- [VirtualSMC EC documentation](https://github.com/acidanthera/VirtualSMC/blob/master/Docs/EmbeddedControllers.md)
