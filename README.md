# AI Overlay 2.0

A minimal desktop screen-overlay utility built with Python and the Google Gemini API, packaged for Windows using PyInstaller.

## Features

- **Targeted Screen Capture:** Scans the top-right area of the screen on demand without covering the workspace.
- **Gemini API Integration:** Sends the captured region to the Google Gemini API to analyze on-screen questions or tests.
- **Subtle Visual Indicator:** Renders a small overlay dot next to the detected answer instead of popping up a large text window.
- **Simple Hotkey Controls:** Quick single-key triggers for scanning and exiting.
- **Standalone Build:** Packaged as a Windows executable (`.exe`) via PyInstaller.

## Usage

1. Run the application (via the compiled `.exe` or from source).
2. Make sure the question or test is visible in the **top-right area of your screen**.
3. Use the hotkeys:
   - **`,` (Comma):** Scans the top-right area of the screen and displays a small dot in the overlay near the detected answer.
   - **`.` (Period):** Closes the program.

## Quick Start (Windows Executable)

1. Go to the [Releases](https://github.com/Arch1e99/AI-Overlay-2.0/releases) section and download the latest `.exe` file.
2. Create a plain text file named `api_key.txt` in the same folder as the `.exe` and paste your Gemini API key inside.
3. Run the executable.

## Run from Source

### Prerequisites

- Python 3.13
- A Google Gemini API key

### Setup

1. Clone the repository:
   ```bash
   git clone [https://github.com/Arch1e99/AI-Overlay-2.0.git](https://github.com/Arch1e99/AI-Overlay-2.0.git)
   cd AI-Overlay-2.0
   ```

2. Create and activate a virtual environment:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\activate
   ```

3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

4. Configure your API key:
   Create a file named `api_key.txt` in the project root (or rename `api_key.example.txt`) and paste your Gemini API key inside.
   > `api_key.txt` is already listed in `.gitignore`.
5. Run the application:
   ```bash
   python overlay_ai_2.py
   ```

## Build Executable (Optional)

To rebuild the standalone Windows executable using the included PyInstaller configuration:

```bash
pyinstaller AI_Overlay_2.spec
```

The compiled executable will be placed in the `dist/` directory.

## Project Structure

```text
AI-Overlay-2.0/
├── overlay_ai_2.py      # Main application source code
├── AI_Overlay_2.spec    # PyInstaller build configuration
├── requirements.txt     # Python dependencies
├── api_key.example.txt  # Optional placeholder template for the API key
├── .gitignore
└── README.md
```
