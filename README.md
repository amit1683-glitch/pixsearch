This project provides a simple pipeline to scan a folder of images, tag them using a pretrained MobileNetV2 model, embed tags into image metadata/sidecar files and generate a static `web/index.html` search UI.

Installation on Windows

**Important: Python 3.14 has very limited wheel availability. Use Python 3.10 or 3.11 for best results.**

### Run the search server in Android Termux

### Option 1: Using Conda (Recommended)

Conda provides prebuilt wheels for all dependencies and is the easiest path on Windows:

```bash
conda create -n imgsearch python=3.10 -y
conda activate imgsearch
conda install -c pytorch pytorch torchvision cpuonly -y
conda install pillow piexif -y
pip install -r requirements.txt
```

### Option 2: Using venv + pip (Python 3.10/3.11 required)

1. Install Python 3.10 from https://www.python.org/downloads/ (or 3.11)
2. Create and activate venv:
   ```bash
   python3.10 -m venv .venv
   .venv\Scripts\activate
   ```
3. Upgrade pip and install dependencies:
   ```bash
   python -m pip install --upgrade pip setuptools wheel
   python -m pip install --only-binary :all: -r requirements.txt
   python -m pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision
   ```

### Option 3: Using Python 3.14 (Not Recommended)

If you must use Python 3.14, you need to install MSVC build tools:
- Download and install Visual C++ Build Tools from https://visualstudio.microsoft.com/visual-cpp-build-tools/
- Then run (but wheels may still not be available):
  ```bash
  python -m pip install --upgrade pip setuptools wheel
  python -m pip install -r requirements.txt
  python -m pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision
  ```

Usage

**Option 1: Fresh Start (scan all images)**
```bash
conda activate imgsearch
python scan_and_tag.py "E:\Organized Media" "C:\Users\Amit\source\repos\pixsearch\web"
```

**Option 2: Resume Mode (skip already-scanned images)**
If the scan crashed or was interrupted, resume from where it left off:
```bash
conda activate imgsearch
python scan_and_tag.py "E:\Organized Media" "C:\Users\Amit\source\repos\pixsearch\web" --resume
```

**Resume mode behavior:**
- Checks for existing `.tags.json` sidecar files next to images
- Skips images that are already in `web/tags.json`
- Only scans new/unscanned images
- Merges results with existing data
- Much faster if you have thousands of images

**Once scan is complete:**
1. Start the HTTP server:
   ```bash
   cd "C:\Users\Amit\source\repos\pixsearch\web"
   python -m http.server 8000
   ```

2. Open in browser: `http://localhost:8000/index.html`

3. Search by tags — images are served from `E:\Organized Media` via HTTP

**How it works:**
- `scan_and_tag.py` scans images, generates AI tags using MobileNetV2, saves to `web/tags.json`
- `server.py` serves the web UI and streams images from the source folder via `/image?path=` API
- `web/index.html` and `web/search.js` provide a Google-like search interface

Notes
- The script uses MobileNetV2 (ImageNet); tags are ImageNet labels (e.g. `dog`, `car`, `beach` when available).
- The script will try to embed tags in EXIF (JPEG) or PNG text chunk when possible. Sidecar `.tags.json` files are always written and are the canonical source for the UI.
- For large collections or production use, replace MobileNetV2 with an object-detection or specialized classifier and consider a proper database or search index.

The lightweight web server can run in Termux without installing the image-scanning dependencies. Install Python and Git in Termux, grant shared-storage access, and clone the project:

```bash
pkg update
pkg install python git
termux-setup-storage
git clone https://github.com/amit1683-glitch/pixsearch.git
cd pixsearch
```

Copy the generated `web/tags.json` to the project's `web` folder on the phone. Copy the image library to `/storage/28EC2673EC263C06/Organized Media` while preserving the same directory structure used when it was scanned, then start the server:

```bash
python web/server.py
```

On Android, the server uses `/storage/28EC2673EC263C06/Organized Media` as its default image root. Set `PIXSEARCH_IMAGE_ROOT` only if your image library is elsewhere. Open `http://localhost:8000/` in the Android browser. Set `PIXSEARCH_PORT` to use a different port. `PIXSEARCH_HOST` defaults to `127.0.0.1`, keeping the server accessible only from the phone itself. The existing `fullPath` entries in `tags.json` are matched to their relative `path` values, so the image root can differ from the original computer's path.

Image scanning is a separate step and uses PyTorch/torchvision, which are not generally available as standard Termux packages. Scan on a supported desktop and transfer `tags.json` and the matching image folders to the phone.
