#!/usr/bin/env python3
"""
EC (Embedded Controller) Explorer for Intel NUC Hades Canyon.
Attempts to access fan control and other EC-managed data.

Based on reverse engineering research from:
- VirtualSMC/Acidanthera EC documentation
- Intel NUC BIOS/EC firmware analysis
"""

import os
import struct
from pathlib import Path
from typing import Optional, Dict, List, Tuple
from dataclasses import dataclass


def read_file(path: str, binary: bool = False) -> Optional[bytes]:
    """Read a file, return None on error."""
    try:
        mode = 'rb' if binary else 'r'
        with open(path, mode) as f:
            return f.read() if binary else f.read().encode()
    except (IOError, PermissionError):
        return None


@dataclass
class FanInfo:
    """Fan information."""
    id: int
    name: str
    cur_state: int
    max_state: int
    thermal_zone: Optional[str] = None


@dataclass
class ThermalZone:
    """Thermal zone information."""
    name: str
    type: str
    temp_mc: int  # millicelsius
    trip_points: List[Tuple[str, int]] = None  # (type, temp)
    cooling_devices: List[str] = None


class ECExplorer:
    """Explore EC and ACPI thermal interfaces."""

    THERMAL_PATH = "/sys/class/thermal"
    ACPI_PATH = "/sys/firmware/acpi"
    EC_DEBUG_PATH = "/sys/kernel/debug/ec"

    def __init__(self):
        self.fans: List[FanInfo] = []
        self.thermal_zones: List[ThermalZone] = []
        self.ec_data: Optional[bytes] = None

    def discover_fans(self) -> List[FanInfo]:
        """Discover all fan cooling devices."""
        self.fans = []
        cooling_path = Path(self.THERMAL_PATH)

        for device in sorted(cooling_path.glob("cooling_device*")):
            type_file = device / "type"
            if not type_file.exists():
                continue

            device_type = type_file.read_text().strip()
            if device_type != "Fan":
                continue

            fan_id = int(device.name.replace("cooling_device", ""))
            cur_state = int((device / "cur_state").read_text().strip())
            max_state = int((device / "max_state").read_text().strip())

            # Try to find associated thermal zone
            thermal_zone = None
            for tz in cooling_path.glob("thermal_zone*"):
                cdevs = tz / "cdev0_trip_point"  # Simplified check
                if cdevs.exists():
                    # More complex linking logic would go here
                    pass

            self.fans.append(FanInfo(
                id=fan_id,
                name=f"Fan{fan_id - 7}",  # Adjust based on observed numbering
                cur_state=cur_state,
                max_state=max_state,
                thermal_zone=thermal_zone
            ))

        return self.fans

    def discover_thermal_zones(self) -> List[ThermalZone]:
        """Discover all thermal zones."""
        self.thermal_zones = []
        thermal_path = Path(self.THERMAL_PATH)

        for zone in sorted(thermal_path.glob("thermal_zone*")):
            try:
                zone_type = (zone / "type").read_text().strip()
                temp = int((zone / "temp").read_text().strip())

                tz = ThermalZone(
                    name=zone.name,
                    type=zone_type,
                    temp_mc=temp,
                    trip_points=[],
                    cooling_devices=[]
                )

                # Read trip points
                for i in range(10):
                    trip_type_file = zone / f"trip_point_{i}_type"
                    trip_temp_file = zone / f"trip_point_{i}_temp"
                    if trip_type_file.exists() and trip_temp_file.exists():
                        trip_type = trip_type_file.read_text().strip()
                        trip_temp = int(trip_temp_file.read_text().strip())
                        tz.trip_points.append((trip_type, trip_temp))
                    else:
                        break

                # Read associated cooling devices
                for cdev in zone.glob("cdev*"):
                    if cdev.is_symlink():
                        target = cdev.resolve().name
                        tz.cooling_devices.append(target)

                self.thermal_zones.append(tz)
            except (IOError, ValueError):
                continue

        return self.thermal_zones

    def try_read_ec_memory(self) -> Optional[bytes]:
        """Try to read EC memory via debugfs."""
        try:
            ec_file = Path(self.EC_DEBUG_PATH) / "ec0" / "io"
            if ec_file.exists():
                data = read_file(str(ec_file), binary=True)
                if data:
                    self.ec_data = data
                    return data
        except PermissionError:
            pass
        return None

    def analyze_ec_memory(self) -> Dict[str, any]:
        """Analyze EC memory contents if available."""
        if not self.ec_data:
            return {}

        result = {}

        # Common EC register locations (NUC-specific, based on research)
        # These are educated guesses based on typical Intel EC layouts
        EC_REGISTERS = {
            0x00: "EC_VERSION",
            0x01: "EC_CONFIG",
            0x10: "FAN1_PWM",
            0x11: "FAN2_PWM",
            0x12: "FAN1_RPM_L",
            0x13: "FAN1_RPM_H",
            0x14: "FAN2_RPM_L",
            0x15: "FAN2_RPM_H",
            0x20: "CPU_TEMP",
            0x21: "GPU_TEMP",
            0x22: "AMBIENT_TEMP",
            0x30: "POWER_STATUS",
            0x31: "BATTERY_STATUS",
        }

        for offset, name in EC_REGISTERS.items():
            if offset < len(self.ec_data):
                value = self.ec_data[offset]
                result[name] = {
                    'offset': f"0x{offset:02X}",
                    'value': value,
                    'hex': f"0x{value:02X}"
                }

        # Try to decode fan RPM (common formula: RPM = 60 * 1000000 / (value * EC_CLK))
        if 0x12 < len(self.ec_data) and 0x13 < len(self.ec_data):
            rpm_raw = self.ec_data[0x12] | (self.ec_data[0x13] << 8)
            if rpm_raw > 0:
                # Typical EC clock divisors
                for divisor in [2, 4, 8]:
                    rpm = 60 * 1000000 // (rpm_raw * divisor) if rpm_raw else 0
                    if 500 < rpm < 10000:  # Reasonable fan RPM range
                        result['FAN1_RPM_CALCULATED'] = {
                            'raw': rpm_raw,
                            'divisor': divisor,
                            'rpm': rpm
                        }
                        break

        return result

    def get_acpi_tables(self) -> List[str]:
        """List available ACPI tables."""
        tables_path = Path("/sys/firmware/acpi/tables")
        if tables_path.exists():
            return [t.name for t in tables_path.iterdir() if t.is_file()]
        return []

    def get_system_info(self) -> Dict[str, str]:
        """Get system identification info."""
        info = {}

        dmi_path = Path("/sys/class/dmi/id")
        if dmi_path.exists():
            for field in ["product_name", "product_version", "bios_version", "board_name"]:
                try:
                    info[field] = (dmi_path / field).read_text().strip()
                except (IOError, PermissionError):
                    pass

        return info

    def print_report(self):
        """Print a comprehensive report."""
        print("=" * 60)
        print("Intel NUC Hades Canyon EC/Thermal Explorer")
        print("=" * 60)

        # System info
        info = self.get_system_info()
        print(f"\nSystem: {info.get('product_name', 'Unknown')}")
        print(f"BIOS: {info.get('bios_version', 'Unknown')}")

        # Thermal zones
        print("\n--- Thermal Zones ---")
        zones = self.discover_thermal_zones()
        for tz in zones:
            print(f"\n{tz.name} ({tz.type}):")
            print(f"  Temperature: {tz.temp_mc / 1000:.1f}C")
            if tz.trip_points:
                print("  Trip points:")
                for tp_type, tp_temp in tz.trip_points:
                    print(f"    {tp_type}: {tp_temp / 1000:.1f}C")
            if tz.cooling_devices:
                print(f"  Cooling devices: {', '.join(tz.cooling_devices)}")

        # Fans
        print("\n--- Fan Cooling Devices ---")
        fans = self.discover_fans()
        for fan in fans:
            state_pct = (fan.cur_state / fan.max_state * 100) if fan.max_state else 0
            print(f"{fan.name} (cooling_device{fan.id}):")
            print(f"  State: {fan.cur_state}/{fan.max_state} ({state_pct:.0f}%)")

        # EC memory
        print("\n--- EC Memory (if accessible) ---")
        ec_data = self.try_read_ec_memory()
        if ec_data:
            print(f"EC memory size: {len(ec_data)} bytes")
            analysis = self.analyze_ec_memory()
            for name, data in analysis.items():
                print(f"  {name}: {data}")
        else:
            print("EC memory not accessible (requires root + ec_sys module)")
            print("Try: sudo modprobe ec_sys write_support=1")

        # ACPI tables
        print("\n--- ACPI Tables ---")
        tables = self.get_acpi_tables()
        print(f"Available: {', '.join(tables[:10])}...")

        # Recommendations
        print("\n--- Fan Control Notes ---")
        print("""
The Intel NUC Hades Canyon uses an ACPI-controlled EC for fan management.
Fan speed is controlled by thermal policies defined in the BIOS.

BIOS Fan Profiles:
  - Quiet: Lower fan speeds, higher temperatures allowed
  - Balanced: Default thermal/noise balance
  - Cool: Aggressive cooling, louder fans
  - Custom: User-defined fan curves (via BIOS)

To modify fan behavior:
  1. Access BIOS (F2 during boot)
  2. Navigate to Cooling section
  3. Select fan profile or create custom curve

For programmatic fan control, you would need to:
  1. Reverse engineer the EC registers (risky!)
  2. Use WMI/ACPI methods if exposed
  3. Patch DSDT table (advanced, warranty-voiding)
""")


if __name__ == "__main__":
    explorer = ECExplorer()
    explorer.print_report()
