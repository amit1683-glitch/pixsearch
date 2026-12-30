#!/usr/bin/env python3
"""Image proxy server for pixsearch"""
import os
import sys
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from http.server import HTTPServer, SimpleHTTPRequestHandler
import urllib.parse
import mimetypes

WEB_ROOT = Path(__file__).parent.resolve()
TAGS_FILE = WEB_ROOT / 'tags.json'
FEEDBACK_FILE = WEB_ROOT / 'feedback.json'
CORRECTIONS_FILE = WEB_ROOT / 'tag_corrections.json'
CUSTOM_TAGS_FILE = WEB_ROOT / 'custom_tags.json'
DEFAULT_ANDROID_IMAGE_ROOT = '/storage/28EC2673EC263C06/Organized Media'


def read_json(path, fallback):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return fallback


def write_json(path, data):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


def find_tailscale_cli():
    tailscale = shutil.which('tailscale')
    if not tailscale:
        installed_cli = Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'Tailscale' / 'tailscale.exe'
        if installed_cli.is_file():
            tailscale = str(installed_cli)
    return tailscale


def start_tailscale_serve(port):
    tailscale = find_tailscale_cli()
    if not tailscale:
        print('Tailscale CLI not found; skipping Tailscale Serve setup.')
        return
    try:
        result = subprocess.run(
            [tailscale, 'serve', '--bg', f'http://127.0.0.1:{port}'],
            capture_output=True,
            text=True,
            timeout=20
        )
        output = (result.stdout or result.stderr).strip()
        if result.returncode == 0:
            print(output or 'Tailscale Serve is configured.')
        else:
            print(f'Tailscale Serve setup failed: {output or result.returncode}')
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f'Tailscale Serve setup failed: {error}')


def reset_tailscale_serve():
    tailscale = find_tailscale_cli()
    if not tailscale:
        return
    try:
        result = subprocess.run(
            [tailscale, 'serve', 'reset'],
            capture_output=True,
            text=True,
            timeout=20
        )
        output = (result.stdout or result.stderr).strip()
        if result.returncode == 0:
            print(output or 'Tailscale Serve has been reset.')
        else:
            print(f'Tailscale Serve reset failed: {output or result.returncode}')
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f'Tailscale Serve reset failed: {error}')


class ImageProxyHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = parsed.query

        if path == '/api/custom-tags':
            custom_tags = read_json(CUSTOM_TAGS_FILE, {'tags': []})
            tags = custom_tags.get('tags', []) if isinstance(custom_tags, dict) else []
            self.send_json(200, {'tags': tags if isinstance(tags, list) else []})
            return

        if path == '/api/feedback':
            self.send_json(200, read_json(FEEDBACK_FILE, {'votes': {}}))
            return

        # Image proxy endpoint: /img?path=...
        if path == '/img' and query:
            params = urllib.parse.parse_qs(query)
            img_path_param = params.get('path', [None])[0]

            if img_path_param:
                try:
                    img_path = urllib.parse.unquote(img_path_param)
                    image_root = os.environ.get('PIXSEARCH_IMAGE_ROOT')
                    if image_root is None and os.environ.get('ANDROID_ROOT'):
                        image_root = DEFAULT_ANDROID_IMAGE_ROOT
                    if image_root:
                        index = read_json(TAGS_FILE, {})
                        images = index if isinstance(index, list) else index.get('images', [])
                        image = next(
                            (item for item in images if item.get('fullPath') == img_path),
                            None
                        )
                        relative_path = image.get('path', img_path) if image else img_path
                        image_root = Path(image_root).expanduser().resolve()
                        img_file = (image_root / relative_path.replace('\\', '/')).resolve()
                        try:
                            img_file.relative_to(image_root)
                        except ValueError:
                            self.send_error(403, 'Image path is outside the configured image folder')
                            return
                    else:
                        img_file = Path(img_path)

                    print(f"[IMG] Requesting: {img_file.name}")

                    if img_file.exists() and img_file.is_file():
                        # Read image
                        with open(img_file, 'rb') as f:
                            data = f.read()

                        # Detect MIME type
                        mime_type, _ = mimetypes.guess_type(str(img_file))
                        if not mime_type:
                            mime_type = 'application/octet-stream'

                        # Send response
                        self.send_response(200)
                        self.send_header('Content-type', mime_type)
                        self.send_header('Content-Length', len(data))
                        self.send_header('Cache-Control', 'max-age=3600')
                        self.send_header('Access-Control-Allow-Origin', '*')
                        self.end_headers()
                        self.wfile.write(data)
                        print(f"  ? Sent {len(data)} bytes")
                        return
                except Exception as e:
                    print(f"[IMG ERROR] {e}")

            # Image not found
            self.send_error(404, 'Image not found')
            return

        # Serve static files (index.html, search.js, tags.json)
        if path == '/' or path == '':
            path = '/index.html'

        path = path.lstrip('/')
        file_path = WEB_ROOT / path

        # Security: prevent directory traversal
        if '..' in str(file_path) or not str(file_path).startswith(str(WEB_ROOT)):
            self.send_error(403, 'Forbidden')
            return

        if file_path.exists() and file_path.is_file():
            try:
                with open(file_path, 'rb') as f:
                    data = f.read()

                mime_type, _ = mimetypes.guess_type(str(file_path))
                if not mime_type:
                    mime_type = 'text/plain'

                # Avoid stale HTML, JS, and JSON during development
                cache_control = 'no-cache' if file_path.suffix in ['.html', '.js', '.json'] else 'max-age=3600'

                self.send_response(200)
                self.send_header('Content-type', mime_type)
                self.send_header('Content-Length', len(data))
                self.send_header('Cache-Control', cache_control)
                self.end_headers()
                self.wfile.write(data)
            except Exception as e:
                self.send_error(500, f'Error: {e}')
        else:
            self.send_error(404, 'File not found')

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        if path not in {'/api/feedback', '/api/tag-corrections', '/api/custom-tags'}:
            self.send_error(404, 'Endpoint not found')
            return

        try:
            content_length = int(self.headers.get('Content-Length', '0'))
            if content_length <= 0 or content_length > 262144:
                self.send_error(413, 'Invalid request size')
                return
            payload = json.loads(self.rfile.read(content_length).decode('utf-8'))
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            self.send_error(400, 'Invalid JSON')
            return

        if path == '/api/custom-tags':
            raw_tag = payload.get('tag') if isinstance(payload, dict) else None
            if not isinstance(raw_tag, str):
                self.send_error(400, 'Tag must be text')
                return
            tag = ' '.join(raw_tag.strip().lower().split())[:80]
            if not tag:
                self.send_error(400, 'Tag cannot be empty')
                return
            custom_tags = read_json(CUSTOM_TAGS_FILE, {'tags': []})
            tags = custom_tags.get('tags', []) if isinstance(custom_tags, dict) else []
            if not isinstance(tags, list):
                tags = []
            tags = [item for item in tags if isinstance(item, str)]
            if tag not in tags:
                tags.append(tag)
            write_json(CUSTOM_TAGS_FILE, {'tags': tags})
            self.send_json(200, {'ok': True, 'tags': tags})
            return

        full_path = payload.get('fullPath') if isinstance(payload, dict) else None
        index = read_json(TAGS_FILE, {})
        images = index if isinstance(index, list) else index.get('images', [])
        image = next((item for item in images if item.get('fullPath') == full_path), None)
        if not image:
            self.send_error(404, 'Image not found in the search index')
            return

        if path == '/api/feedback':
            vote = payload.get('vote')
            if not isinstance(vote, int) or isinstance(vote, bool) or vote not in {-1, 1}:
                self.send_error(400, 'Vote must be 1 or -1')
                return
            feedback = read_json(FEEDBACK_FILE, {'votes': {}})
            if not isinstance(feedback, dict):
                feedback = {'votes': {}}
            votes = feedback.setdefault('votes', {})
            if not isinstance(votes, dict):
                votes = feedback['votes'] = {}
            votes[full_path] = {
                'path': image.get('path', ''),
                'fullPath': full_path,
                'tags': image.get('tags', []),
                'tagScores': image.get('tagScores', {}),
                'vote': vote,
                'updatedAt': datetime.now(timezone.utc).isoformat()
            }
            write_json(FEEDBACK_FILE, feedback)
            self.send_json(200, {'ok': True, 'vote': vote})
            return

        raw_tags = payload.get('tags')
        if not isinstance(raw_tags, list) or len(raw_tags) > 50:
            self.send_error(400, 'Tags must be a list of at most 50 items')
            return
        tags = []
        for tag in raw_tags:
            if not isinstance(tag, str):
                continue
            tag = ' '.join(tag.strip().lower().split())[:80]
            if tag and tag not in tags:
                tags.append(tag)

        corrections = read_json(CORRECTIONS_FILE, {})
        if not isinstance(corrections, dict):
            corrections = {}
        corrections[full_path] = {'path': image.get('path', ''), 'tags': tags}
        write_json(CORRECTIONS_FILE, corrections)
        image['tags'] = tags
        image['tagScores'] = {}
        write_json(TAGS_FILE, index)
        self.send_json(200, {'ok': True, 'tags': tags})

    def send_json(self, status, data):
        encoded = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', len(encoded))
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, format, *args):
        # Suppress noisy logging
        if '404' not in format:
            print(f"[{self.client_address[0]}] {format % args}")

if __name__ == '__main__':
    HOST = os.environ.get('PIXSEARCH_HOST', '127.0.0.1')
    PORT = int(os.environ.get('PIXSEARCH_PORT', '8000'))

    print(f"?? PixSearch Server")
    print(f"?? Web root: {WEB_ROOT}")
    print(f"?? URL: http://localhost:{PORT}/index.html")
    print(f"???  Image proxy: /img?path=<url-encoded-path>")
    print()

    server = HTTPServer((HOST, PORT), ImageProxyHandler)
    start_tailscale_serve(PORT)
    print(f"? Listening on port {PORT}")
    print("Press Ctrl+C to stop\n")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n?? Server stopped")
    finally:
        server.server_close()
        reset_tailscale_serve()
