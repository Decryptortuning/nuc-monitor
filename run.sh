#!/bin/bash
# NUC Hades Canyon Hardware Monitor launcher

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Activate virtual environment
source venv/bin/activate

# Check for sudo (needed for some sensors)
if [ "$EUID" -ne 0 ]; then
    echo "Note: Running without root. Some sensors (Intel GPU debugfs, RAPL) may not be accessible."
    echo "Run with 'sudo ./run.sh' for full access."
    echo ""
fi

case "${1:-tui}" in
    tui|dashboard)
        python dashboard.py
        ;;
    cli)
        shift
        python monitor_cli.py "$@"
        ;;
    test)
        python hardware.py
        ;;
    *)
        echo "Usage: $0 [tui|cli|test]"
        echo "  tui  - Launch full TUI dashboard (default)"
        echo "  cli  - Launch compact CLI monitor"
        echo "  test - Test hardware module"
        exit 1
        ;;
esac
