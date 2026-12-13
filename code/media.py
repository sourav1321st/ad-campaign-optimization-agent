import hashlib
import json
import sys
from pathlib import Path

from PIL import Image

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / ".media-tools"))
import imageio_ffmpeg

data = root / "dataset"
cache = {}
for ext in ("jpg", "mp4"):
    files = sorted(data.rglob("*." + ext))
    sheet = Image.new(
        "RGB", (900, ((len(files) + 5) // 6) * 120 if ext == "jpg" else len(files) * 90)
    )
    for n, f in enumerate(files):
        key = f.relative_to(data).as_posix()
        print(n, key, flush=True)
        obs = {"sha256": hashlib.sha256(f.read_bytes()).hexdigest()}
        if ext == "jpg":
            im = Image.open(f).convert("RGB")
            obs["size"] = im.size
            im.thumbnail((149, 119))
            sheet.paste(im, (n % 6 * 150, n // 6 * 120))
        else:
            frames = imageio_ffmpeg.read_frames(
                str(f),
                pix_fmt="rgb24",
                output_params=[
                    "-vf",
                    "fps=2,scale=126:90:force_original_aspect_ratio=decrease,pad=126:90:(ow-iw)/2:(oh-ih)/2",
                ],
            )
            meta = next(frames)
            imgs = [Image.frombytes("RGB", (126, 90), b) for b in frames]
            obs["duration"] = meta["duration"]
            obs["samples"] = [
                round(j * (len(imgs) - 1) / 6) / 2 + 0.25 for j in range(7)
            ]
            for j, sec in enumerate(obs["samples"]):
                sheet.paste(imgs[int(sec * 2)], (126 * j, n * 90))
        obs["index"] = n
        cache[key] = obs
    sheet.save(root / (ext + ".jpg"))
Path(__file__).with_name("assets.json").write_text(json.dumps(cache, indent=1))
