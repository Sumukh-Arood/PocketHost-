# Contributing to PocketHost

Contributions, bug reports, device compatibility notes, and pull requests are welcome!

## Development Setup

1. Clone the repository and create a virtual environment:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate  # Windows PowerShell: .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
2. Run the full test suite before and after your changes:
   ```bash
   pytest -v
   ```
3. Keep line endings **LF (`\n`)** on all `.sh`, `.py`, and `.conf` files so scripts execute cleanly inside Android Termux and Ubuntu PRoot.
4. Never commit `.env`, `.venv`, credentials, or device-specific tokens.
