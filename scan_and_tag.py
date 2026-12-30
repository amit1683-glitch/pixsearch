#!/usr/bin/env python3
"""
Scan a folder of images, score candidate tags with OpenCLIP (or thresholded MobileNetV2),
write tags into sidecar .tags.json files and attempt to embed tags into image metadata.
Generates `web/tags.json` consumable by a static search UI in `web/index.html`.

Usage: python scan_and_tag.py /path/to/images
"""
import os
import sys
import json
from pathlib import Path
from PIL import Image, PngImagePlugin
import numpy as np
import time

try:
    import torch
    import torchvision.transforms as transforms
    import torchvision.models as models
except Exception:
    print("PyTorch/torchvision not available. Install requirements.txt first.")
    raise
import urllib.request

try:
    import piexif
except Exception:
    piexif = None

MODEL = None
LABELS = None
CLIP_MODEL = None
CLIP_PREPROCESS = None
CLIP_TOKENIZER = None
CLIP_TAGS = None
CLIP_TEXT_FEATURES = None
CLIP_MIN_SIMILARITY = 0.20
MOBILENET_MIN_PROBABILITY = 0.10

CUSTOM_TAGS = {
    'person', 'people', 'animal', 'pet', 'wildlife', 'bird', 'mammal',
    'dog', 'cat', 'horse', 'fish', 'insect', 'reptile', 'plant', 'flower',
    'tree', 'food', 'drink', 'fruit', 'vegetable', 'dessert', 'vehicle',
    'car', 'truck', 'bus', 'bicycle', 'motorcycle', 'airplane', 'boat',
    'building', 'house', 'interior', 'landscape', 'nature', 'beach', 'mountain',
    'forest', 'lake', 'ocean', 'river', 'sky', 'sunset', 'city', 'street',
    'indoors', 'outdoors', 'portrait', 'group', 'sports', 'art', 'document',
    'screenshot', 'toy', 'furniture', 'clothing', 'technology'
}

IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.bmp'}
BATCH_SIZE = 8  # Process multiple images at once for speed
PROCESS_COUNT = 0


def load_imagenet_labels():
    global LABELS
    if LABELS is not None:
        return LABELS
    p = Path('imagenet_classes.txt')
    if not p.exists():
        url = 'https://raw.githubusercontent.com/pytorch/hub/master/imagenet_classes.txt'
        try:
            print("Downloading ImageNet labels...")
            urllib.request.urlretrieve(url, str(p))
        except Exception as e:
            print(f"Failed to download labels: {e}")
            LABELS = []
            return LABELS
    LABELS = [l.strip() for l in p.read_text(encoding='utf-8').splitlines()]
    print(f"Loaded {len(LABELS)} ImageNet labels")
    return LABELS


def load_custom_tags(out_web_dir):
    path = Path(out_web_dir) / 'custom_tags.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        tags = data.get('tags', []) if isinstance(data, dict) else []
        return {
            ' '.join(tag.strip().lower().split())[:80]
            for tag in tags if isinstance(tag, str) and tag.strip()
        }
    except (OSError, json.JSONDecodeError):
        return set()


def load_model(out_web_dir=Path('web')):
    global MODEL, CLIP_MODEL, CLIP_PREPROCESS, CLIP_TOKENIZER, CLIP_TAGS, CLIP_TEXT_FEATURES
    if CLIP_MODEL is not None or MODEL is not None:
        return CLIP_MODEL or MODEL

    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    try:
        import open_clip

        print("Loading OpenCLIP ViT-B-32 model (first run downloads model weights)...")
        CLIP_MODEL, _, CLIP_PREPROCESS = open_clip.create_model_and_transforms(
            'ViT-B-32', pretrained='laion2b_s34b_b79k'
        )
        CLIP_MODEL = CLIP_MODEL.to(device).eval()
        CLIP_TOKENIZER = open_clip.get_tokenizer('ViT-B-32')
        labels = load_imagenet_labels()
        CLIP_TAGS = sorted(CUSTOM_TAGS | load_custom_tags(out_web_dir) | {
            label.split(',')[0].strip().lower().replace('_', ' ')
            for label in labels if label.strip()
        })
        prompts = [f"a photo of {tag}" for tag in CLIP_TAGS]
        with torch.no_grad():
            tokens = CLIP_TOKENIZER(prompts).to(device)
            CLIP_TEXT_FEATURES = CLIP_MODEL.encode_text(tokens)
            CLIP_TEXT_FEATURES /= CLIP_TEXT_FEATURES.norm(dim=-1, keepdim=True)
        print(f"OpenCLIP loaded on {device} with {len(CLIP_TAGS)} candidate tags")
        return CLIP_MODEL
    except Exception as e:
        print(f"OpenCLIP unavailable ({e}); falling back to MobileNetV2")
        CLIP_MODEL = None
        CLIP_PREPROCESS = None
        CLIP_TOKENIZER = None
        CLIP_TAGS = None
        CLIP_TEXT_FEATURES = None

    print("Loading MobileNetV2 fallback model...")
    try:
        MODEL = models.mobilenet_v2(weights=models.MobileNet_V2_Weights.IMAGENET1K_V1)
    except (TypeError, AttributeError):
        MODEL = models.mobilenet_v2(pretrained=True)
    MODEL = MODEL.to(device).eval()
    print(f"Model loaded on {device}")
    load_imagenet_labels()
    return MODEL


def predict_tags_with_scores(img_path, top_k=5):
    try:
        img = Image.open(img_path).convert('RGB')
    except Exception as e:
        raise Exception(f"Cannot open image: {str(e)}")

    model = load_model()
    device = next(model.parameters()).device
    try:
        with torch.no_grad():
            if CLIP_MODEL is not None:
                input_tensor = CLIP_PREPROCESS(img).unsqueeze(0).to(device)
                image_features = CLIP_MODEL.encode_image(input_tensor)
                image_features /= image_features.norm(dim=-1, keepdim=True)
                scores = (image_features @ CLIP_TEXT_FEATURES.T)[0]
                values, indices = torch.topk(scores, min(top_k, len(scores)))
                selected = [
                    (CLIP_TAGS[idx], float(score))
                    for score, idx in zip(values.tolist(), indices.tolist())
                    if score >= CLIP_MIN_SIMILARITY
                ]
            else:
                preprocess = transforms.Compose([
                    transforms.Resize(256),
                    transforms.CenterCrop(224),
                    transforms.ToTensor(),
                    transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
                ])
                input_tensor = preprocess(img).unsqueeze(0).to(device)
                probabilities = torch.nn.functional.softmax(model(input_tensor)[0], dim=0)
                values, indices = torch.topk(probabilities, min(top_k, len(probabilities)))
                labels = load_imagenet_labels()
                selected = [
                    (labels[idx].split(',')[0].strip().lower().replace('_', ' '), float(score))
                    for score, idx in zip(values.tolist(), indices.tolist())
                    if score >= MOBILENET_MIN_PROBABILITY and idx < len(labels)
                ]
    except Exception as e:
        raise Exception(f"Model inference failed: {str(e)}")

    unique = {}
    for tag, score in selected:
        unique[tag] = max(score, unique.get(tag, 0.0))
    return list(unique), unique


def predict_tags(img_path, top_k=5):
    tags, _ = predict_tags_with_scores(img_path, top_k)
    return tags


def embed_tags_to_jpeg(path: Path, tags):
    if piexif is None:
        return False
    try:
        tags_str = ', '.join(tags)
        exif_dict = {"0th": {}}
        # ImageDescription
        exif_dict['0th'][piexif.ImageIFD.ImageDescription] = tags_str.encode('utf-8')
        exif_bytes = piexif.dump(exif_dict)
        piexif.insert(exif_bytes, str(path))
        return True
    except Exception:
        return False


def embed_tags_to_png(path: Path, tags):
    try:
        img = Image.open(path)
        meta = img.info
        pnginfo = PngImagePlugin.PngInfo()
        for k, v in meta.items():
            try:
                pnginfo.add_text(k, str(v))
            except Exception:
                pass
        pnginfo.add_text('Description', ', '.join(tags))
        img.save(path, pnginfo=pnginfo)
        return True
    except Exception:
        return False


def load_tag_corrections(out_web_dir: Path):
    corrections_path = out_web_dir / 'tag_corrections.json'
    if not corrections_path.exists():
        return {}
    try:
        data = json.loads(corrections_path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except Exception as e:
        print(f"Could not load tag corrections: {e}")
        return {}


def apply_tag_corrections(results, corrections):
    for image in results:
        correction = corrections.get(image.get('fullPath'))
        if correction and isinstance(correction.get('tags'), list):
            image['tags'] = correction['tags']
            image['tagScores'] = {}


def process_folder(root_path: Path, out_web_dir: Path, resume_mode=False):
    global PROCESS_COUNT
    results = []
    root_path = Path(root_path).resolve()
    out_web_dir = Path(out_web_dir).resolve()
    out_web_dir.mkdir(parents=True, exist_ok=True)
    tag_corrections = load_tag_corrections(out_web_dir)
    
    # Load existing results from tags.json if it's valid
    existing_results = {}
    tags_json = out_web_dir / 'tags.json'
    if resume_mode and tags_json.exists():
        try:
            data = json.loads(tags_json.read_text())
            if data and 'images' in data and isinstance(data['images'], list) and len(data['images']) > 0:
                existing_results = {img['fullPath']: img for img in data['images']}
                print(f"? Loaded {len(existing_results)} previously scanned images from tags.json")
            else:
                print("? tags.json is empty, will scan all images")
        except Exception as e:
            print(f"? Could not load previous results: {e}")
    
    # Collect all images and check which ones need scanning
    total_images = 0
    images_to_scan = []
    images_already_done = 0
    
    for dirpath, _, filenames in os.walk(root_path):
        for fname in filenames:
            if Path(fname).suffix.lower() in IMAGE_EXTS:
                full = Path(dirpath) / fname
                total_images += 1
                
                # Check if already scanned (by checking sidecar or existing results)
                if resume_mode:
                    sidecar = full.with_suffix(full.suffix + '.tags.json')
                    if sidecar.exists() or str(full) in existing_results:
                        images_already_done += 1
                        if str(full) in existing_results:
                            results.append(existing_results[str(full)])
                        continue
                
                images_to_scan.append(full)
    
    print(f"\n?? Summary:")
    print(f"  Total images found: {total_images}")
    print(f"  Already scanned: {images_already_done}")
    print(f"  Need to scan: {len(images_to_scan)}")
    
    if len(images_to_scan) == 0:
        print("\n? All images already scanned!")
        print(f"? Total in index: {len(results)} images")
        apply_tag_corrections(results, tag_corrections)
        output_data = {"sourceFolder": str(root_path), "images": results}
        tags_json.write_text(json.dumps(output_data, ensure_ascii=False, indent=2))
        return
    
    PROCESS_COUNT = 0
    start_time = time.time()
    skipped_count = 0

    for idx, full in enumerate(images_to_scan):
        ext = full.suffix.lower()
        rel = os.path.relpath(full, start=root_path)
        
        PROCESS_COUNT += 1
        elapsed = time.time() - start_time
        eta = (elapsed / PROCESS_COUNT) * (len(images_to_scan) - PROCESS_COUNT) if PROCESS_COUNT > 0 else 0
        print(f"[{PROCESS_COUNT}/{len(images_to_scan)}] {rel} (ETA: {int(eta)}s)")
        
        try:
            tags, tag_scores = predict_tags_with_scores(full, top_k=5)
        except Exception as e:
            print(f"  ? ERROR: {type(e).__name__}: {str(e)[:100]}")
            skipped_count += 1
            continue
        
        # Write sidecar
        sidecar = full.with_suffix(full.suffix + '.tags.json')
        data = {
            "path": rel.replace('\\', '/'),
            "fullPath": str(full),
            "tags": tags,
            "tagScores": {tag: round(score, 4) for tag, score in tag_scores.items()}
        }
        try:
            sidecar.write_text(json.dumps(data, ensure_ascii=False))
        except Exception as e:
            safe_name = full.name.replace(':', '_').replace('\\', '_').replace('/', '_') + '.tags.json'
            sidecar_fallback = out_web_dir / safe_name
            try:
                sidecar_fallback.write_text(json.dumps(data, ensure_ascii=False))
            except Exception as e2:
                print(f"  ? Failed to write sidecar: {e2}")

        # Try metadata embedding
        if ext in {'.jpg', '.jpeg'}:
            try:
                embed_tags_to_jpeg(full, tags)
            except Exception:
                pass
        elif ext == '.png':
            try:
                embed_tags_to_png(full, tags)
            except Exception:
                pass
        
        results.append(data)
        
        # Save progress every 50 images (incremental save)
        if PROCESS_COUNT % 50 == 0:
            apply_tag_corrections(results, tag_corrections)
            output_data = {
                "sourceFolder": str(root_path),
                "images": results
            }
            try:
                tags_json.write_text(json.dumps(output_data, ensure_ascii=False, indent=2))
                print(f"  ?? Saved progress ({len(results)} images in index)")
            except Exception as e:
                print(f"  ? Could not save progress: {e}")

    # Final save
    apply_tag_corrections(results, tag_corrections)
    output_data = {
        "sourceFolder": str(root_path),
        "images": results
    }
    tags_json.write_text(json.dumps(output_data, ensure_ascii=False, indent=2))
    
    print(f"\n? Scan Complete!")
    print(f"  Newly scanned: {PROCESS_COUNT} images")
    print(f"  Skipped (errors): {skipped_count}")
    print(f"  Previously scanned: {images_already_done}")
    print(f"  Total in index: {len(results)} images")
    print(f"? Wrote {tags_json}")
    

if __name__ == '__main__':
    if len(sys.argv) < 2:
        print('Usage: python scan_and_tag.py /path/to/images [out_web_dir] [--resume]')
        print('  --resume : Skip images that already have .tags.json sidecar')
        sys.exit(1)
    root = Path(sys.argv[1])
    if not root.exists():
        print('Path does not exist')
        sys.exit(1)
    outdir = Path('web')
    resume_mode = False
    if len(sys.argv) >= 3:
        if sys.argv[2] == '--resume':
            resume_mode = True
        else:
            outdir = Path(sys.argv[2])
    if len(sys.argv) >= 4 and sys.argv[3] == '--resume':
        resume_mode = True
    
    print(f"Starting scan: {root}")
    print(f"Output: {outdir}")
    if resume_mode:
        print("Mode: RESUME (skip already-scanned images)")
    else:
        print("Mode: FRESH START (rescan all images)")
    load_model(outdir)
    process_folder(root, outdir, resume_mode)
